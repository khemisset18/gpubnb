import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import type { PrismaClient } from '@prisma/client';
import { z } from 'zod';
import { FREE_RENTAL_MAX_MINUTES, FREE_RENTAL_MIN_MINUTES, FreeRentalRequestError } from './free-rental-request.js';
import { COMPUTE_BATCH_CONNECTION } from './compute-batch-contract.js';
import { ensureCompatibleMachineWorkspace } from './machine-workspace-catalog.js';
import { admissionRegistry } from './admission-authority.js';
import {
  FREE_EDITOR_SPACES, FREE_RENTAL_SPACES, FreeRentalPersistenceError, type FreeRentalSpace, persistFreeRentalDecision, persistFreeRentalRequest, setFreeRentalOptIn,
  type AdmitAndAllocateFreeCompute,
} from './free-rental-request-service.js';

type Identify = (request: FastifyRequest, reply: FastifyReply) => Promise<{ userId: string } | null | undefined>;
const ids = z.object({ id: z.string().cuid() });
const rateLimit = { max: 10, timeWindow: '1 minute' } as const;
// How long the owner may take to accept a request that starts on acceptance.
const IMMEDIATE_REQUEST_TTL_MS = 60 * 60_000;
// Once accepted by the owner, a person's short rentals that start now need no other click.
// Longer or scheduled ones hold the card away from its owner, who still decides on them.
export const AUTOMATIC_ACCEPTANCE_MAX_MINUTES = 60;

export function registerFreeRentalRequestRoutes(app: FastifyInstance, db: PrismaClient, identify: Identify,
    machineId: string, qualifiedAllocator?: AdmitAndAllocateFreeCompute) {
  function failure(reply: FastifyReply, error: unknown) {
    if (!(error instanceof FreeRentalRequestError || error instanceof FreeRentalPersistenceError)) throw error;
    const status = ['listing_unavailable','owner_required','request_not_found'].includes(error.code) ? 404 : 409;
    return reply.code(status).send({ error:error.code });
  }
  // The owner's listing is their consent to the spaces it offers; the row records it.
  async function prepareSpace(space: FreeRentalSpace) {
    if (space === 'compute') return;
    try {
      const workspace = await ensureCompatibleMachineWorkspace(db,machineId,space);
      await db.machineWorkspace.update({where:{id:workspace.id},data:{enabledByOwner:true}});
    } catch (error) {
      if (error instanceof Error && error.message === `${space}_workspace_incompatible`) {
        throw new FreeRentalPersistenceError('free_compute_runtime_not_qualified');
      }
      throw error;
    }
  }
  app.put('/staging/free-rental-listings/:id/opt-in', {config:{rateLimit}}, async(request,reply)=>{
    const user = await identify(request,reply);
    if (!user) return;
    const { id } = ids.parse(request.params);
    const { enabled } = z.object({enabled:z.boolean()}).strict().parse(request.body);
    const listing = await db.gpuListing.findFirst({where:{id,machineId,ownerId:user.userId},select:{id:true}});
    if (!listing) return reply.code(404).send({error:'listing_unavailable'});
    if (enabled) {
      // The owner's opt-in is also the owner's authorisation of the Compute Workspace.
      try {
        const workspace = await ensureCompatibleMachineWorkspace(db,machineId,'compute');
        await db.machineWorkspace.update({where:{id:workspace.id},data:{enabledByOwner:true}});
      } catch (error) {
        if (error instanceof Error && error.message === 'compute_workspace_incompatible') {
          return reply.code(409).send({error:'free_compute_runtime_not_qualified'});
        }
        throw error;
      }
    }
    try { return await setFreeRentalOptIn(db,{listingId:id,actorId:user.userId,enabled}); }
    catch (error) { return failure(reply,error); }
  });
  app.post('/staging/free-rental-listings/:id/requests', {config:{rateLimit}}, async(request,reply)=>{
    const user = await identify(request,reply);
    if (!user) return;
    const { id } = ids.parse(request.params);
    const payload = z.object({ durationMinutes:z.number().int().min(FREE_RENTAL_MIN_MINUTES).max(FREE_RENTAL_MAX_MINUTES),
      startsAt:z.string().datetime().optional(), space:z.enum(FREE_RENTAL_SPACES).default('compute'),
      // Said by the renter and never checked: the owner also sees the account's own name.
      name:z.string().trim().min(1).max(40).regex(/^[^\p{C}]+$/u).optional() }).strict().safeParse(request.body);
    if (!payload.success) return reply.code(400).send({error:'invalid_free_rental_request'});
    const { space } = payload.data;
    const listing = await db.gpuListing.findFirst({where:{id,machineId},select:{id:true}});
    if (!listing) return reply.code(404).send({error:'listing_unavailable'});
    const nowMs = Date.now(), startsOnAcceptance = payload.data.startsAt === undefined;
    const startsAtMs = payload.data.startsAt === undefined ? nowMs+IMMEDIATE_REQUEST_TTL_MS : Date.parse(payload.data.startsAt);
    // Requests should not live indefinitely. They also cannot be approved at or after their start.
    const expiresAtMs = Math.min(nowMs+86_400_000,startsAtMs);
    let created;
    try {
      created = await persistFreeRentalRequest(db,{
        listingId:id,renterId:user.userId,startsAtMs,expiresAtMs,nowMs,startsOnAcceptance,durationMinutes:payload.data.durationMinutes,workspaceSlug:space,renterLabel:payload.data.name,
      });
    } catch (error) { return failure(reply,error); }
    // The owner lends the card to people they know: they accept each person once by hand for each
    // space, then the next short rentals of that person in that space are automatic.
    const trusted = await db.freeGpuRentalRequest.count({where:{
      ownerId:created.ownerId,renterId:created.renterId,status:'ACCEPTED',acceptedAutomatically:false,workspaceSlug:space}}) > 0;
    if (!qualifiedAllocator || !startsOnAcceptance || !trusted || created.durationMinutes > AUTOMATIC_ACCEPTANCE_MAX_MINUTES) {
      return reply.code(201).send(created);
    }
    // Same transaction, admission and exact allocation as an owner's click.
    try {
      await prepareSpace(space);
      return reply.code(201).send(await persistFreeRentalDecision(db,{
        requestId:created.id,actorId:created.ownerId,decision:'ACCEPT',nowMs:Date.now(),automatic:true},qualifiedAllocator));
    } catch (error) {
      // The renter is told now; nothing may start later without them.
      await db.freeGpuRentalRequest.deleteMany({where:{id:created.id,status:'PENDING'}});
      return failure(reply,error);
    }
  });
  app.get('/staging/free-rental-requests', async(request,reply)=>{
    const user = await identify(request,reply);
    if (!user) return;
    const rows = await db.freeGpuRentalRequest.findMany({
      where:{listing:{machineId},OR:[{renterId:user.userId},{ownerId:user.userId}]},
      orderBy:{requestedAt:'desc'},take:60,
      select:{id:true,renterId:true,ownerId:true,listingId:true,status:true,durationMinutes:true,startsAt:true,expiresAt:true,startsOnAcceptance:true,bookingId:true,workspaceSlug:true,renterLabel:true,
        listing:{select:{title:true}},renter:{select:{pseudonym:true}},
        booking:{select:{workspaceSessions:{where:{OR:[{connectionType:COMPUTE_BATCH_CONNECTION},{machineWorkspace:{workspace:{slug:{in:[...FREE_EDITOR_SPACES]}}}}]},select:{id:true,status:true},take:1}}}},
    });
    const listings = await db.gpuListing.findMany({
      where:{machineId,ownerId:user.userId,status:'ACTIVE',resourceMode:'SELECTED_ACCELERATORS'},
      select:{id:true,title:true,freeRentalEnabled:true},take:20,
    });
    const { EXPERIMENTAL } = admissionRegistry().registry.profiles;
    return { acceptanceAvailable:!!qualifiedAllocator, listings,
      spaces:FREE_RENTAL_SPACES.filter(slug=>EXPERIMENTAL.images.some(image=>image.workspace===slug)),
      requests:rows.map(({ownerId,renterId:_renter,listing,renter,booking,workspaceSlug,...row})=>({...row,space:workspaceSlug,
        role:ownerId===user.userId?'owner':'renter',listingTitle:listing.title,renterName:renter.pseudonym,
        session:booking?.workspaceSessions[0]??null})) };
  });
  app.post('/staging/free-rental-requests/:id/decision', {config:{rateLimit}}, async(request,reply)=>{
    const user = await identify(request,reply);
    if (!user) return;
    const { id } = ids.parse(request.params);
    const { decision } = z.object({decision:z.enum(['ACCEPT','REFUSE'])}).strict().parse(request.body);
    const row = await db.freeGpuRentalRequest.findFirst({where:{ id,ownerId:user.userId,listing:{machineId}},select:{id:true,workspaceSlug:true}});
    if (!row) return reply.code(404).send({error:'request_not_found'});
    try { if (decision === 'ACCEPT') await prepareSpace(row.workspaceSlug as FreeRentalSpace); return await persistFreeRentalDecision(db,{requestId:id,actorId:user.userId,decision,nowMs:Date.now()},qualifiedAllocator); }
    catch (error) { return failure(reply,error); }
  });
}
