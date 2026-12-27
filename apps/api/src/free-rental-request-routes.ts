import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import type { PrismaClient } from '@prisma/client';
import { z } from 'zod';
import { FREE_RENTAL_MAX_MINUTES, FREE_RENTAL_MIN_MINUTES, FreeRentalRequestError } from './free-rental-request.js';
import {
  FreeRentalPersistenceError, persistFreeRentalDecision, persistFreeRentalRequest, setFreeRentalOptIn,
  type AdmitAndAllocateFreeCompute,
} from './free-rental-request-service.js';

type Identify = (request: FastifyRequest, reply: FastifyReply) => Promise<{ userId: string } | null | undefined>;
const ids = z.object({ id: z.string().cuid() });
const rateLimit = { max: 10, timeWindow: '1 minute' } as const;

export function registerFreeRentalRequestRoutes(app: FastifyInstance, db: PrismaClient, identify: Identify,
    machineId: string, qualifiedAllocator?: AdmitAndAllocateFreeCompute) {
  function failure(reply: FastifyReply, error: unknown) {
    if (!(error instanceof FreeRentalRequestError || error instanceof FreeRentalPersistenceError)) throw error;
    const status = ['listing_unavailable','owner_required','request_not_found'].includes(error.code) ? 404 : 409;
    return reply.code(status).send({ error:error.code });
  }
  app.put('/staging/free-rental-listings/:id/opt-in', {config:{rateLimit}}, async(request,reply)=>{
    const user = await identify(request,reply);
    if (!user) return;
    const { id } = ids.parse(request.params);
    const { enabled } = z.object({enabled:z.boolean()}).strict().parse(request.body);
    const listing = await db.gpuListing.findFirst({where:{id,machineId,ownerId:user.userId},select:{id:true}});
    if (!listing) return reply.code(404).send({error:'listing_unavailable'});
    try { return await setFreeRentalOptIn(db,{listingId:id,actorId:user.userId,enabled}); }
    catch (error) { return failure(reply,error); }
  });
  app.post('/staging/free-rental-listings/:id/requests', {config:{rateLimit}}, async(request,reply)=>{
    const user = await identify(request,reply);
    if (!user) return;
    const { id } = ids.parse(request.params);
    const payload = z.object({ durationMinutes:z.number().int().min(FREE_RENTAL_MIN_MINUTES).max(FREE_RENTAL_MAX_MINUTES),
      startsAt:z.string().datetime() }).strict().safeParse(request.body);
    if (!payload.success) return reply.code(400).send({error:'invalid_free_rental_request'});
    const listing = await db.gpuListing.findFirst({where:{id,machineId},select:{id:true}});
    if (!listing) return reply.code(404).send({error:'listing_unavailable'});
    const nowMs = Date.now(), startsAtMs = Date.parse(payload.data.startsAt);
    // Requests should not live indefinitely. They also cannot be approved at or after their start.
    const expiresAtMs = Math.min(nowMs+86_400_000,startsAtMs);
    try {
      return reply.code(201).send(await persistFreeRentalRequest(db,{
        listingId:id,renterId:user.userId,startsAtMs,expiresAtMs,nowMs,durationMinutes:payload.data.durationMinutes,
      }));
    } catch (error) { return failure(reply,error); }
  });
  app.get('/staging/free-rental-requests', async(request,reply)=>{
    const user = await identify(request,reply);
    if (!user) return;
    const rows = await db.freeGpuRentalRequest.findMany({
      where:{listing:{machineId},OR:[{renterId:user.userId},{ownerId:user.userId}]},
      orderBy:{requestedAt:'desc'},take:60,
      select:{id:true,renterId:true,ownerId:true,listingId:true,status:true,durationMinutes:true,startsAt:true,expiresAt:true,bookingId:true},
    });
    return { acceptanceAvailable:!!qualifiedAllocator, requests:rows.map(({ownerId,renterId,...row})=>({...row,role:ownerId===user.userId?'owner':'renter'})) };
  });
  app.post('/staging/free-rental-requests/:id/decision', {config:{rateLimit}}, async(request,reply)=>{
    const user = await identify(request,reply);
    if (!user) return;
    const { id } = ids.parse(request.params);
    const { decision } = z.object({decision:z.enum(['ACCEPT','REFUSE'])}).strict().parse(request.body);
    const row = await db.freeGpuRentalRequest.findFirst({where:{ id,ownerId:user.userId,listing:{machineId}},select:{id:true}});
    if (!row) return reply.code(404).send({error:'request_not_found'});
    try { return await persistFreeRentalDecision(db,{requestId:id,actorId:user.userId,decision,nowMs:Date.now()},qualifiedAllocator); }
    catch (error) { return failure(reply,error); }
  });
}
