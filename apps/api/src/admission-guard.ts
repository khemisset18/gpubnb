import type { FastifyInstance, FastifyReply, FastifyRequest } from 'fastify';
import type { PrismaClient } from '@prisma/client';
import { AdmissionDeniedError, assertBookingStillAdmitted, publicReasons } from './admission-authority.js';

// Route-level admission guard. Every mutating route that acts on a booking or a
// workspace session re-checks, before its handler runs, that the booking holds an
// unrevoked admission decision and that its hardware and driver are still qualified
// for its profile. New routes are covered automatically: any mutating route under
// /bookings/:id/ or /workspace-sessions/:id/ is guarded unless it is listed below as
// a route that only ends, refunds or reads a rental.

const MUTATING = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);
const BOOKING_ROUTE = /^\/bookings\/:(bookingId|id)(\/|$)/;
const SESSION_ROUTE = /^\/workspace-sessions\/:id(\/|$)/;
// Ending a rental must never depend on admission.
export const ADMISSION_EXEMPT_ROUTES: ReadonlySet<string> = new Set([
  'POST /bookings/:id/cancel',
  'POST /workspace-sessions/:id/stop',
]);

export function admissionGuardedRoute(method: string, url: string): boolean {
  if (!MUTATING.has(method)) return false;
  if (ADMISSION_EXEMPT_ROUTES.has(`${method} ${url}`)) return false;
  return BOOKING_ROUTE.test(url) || SESSION_ROUTE.test(url);
}

// Identifies the caller (user id) without answering the request; null when anonymous.
export type AdmissionCaller = (request: FastifyRequest) => Promise<string | null>;

export function registerAdmissionGuard(app: FastifyInstance, db: PrismaClient, caller: AdmissionCaller) {
  const guarded: string[] = [];
  app.addHook('onRoute', route => {
    const methods = Array.isArray(route.method) ? route.method : [route.method];
    const applies = methods.some(method => admissionGuardedRoute(String(method), route.url));
    if (!applies) return;
    guarded.push(`${methods.join(',')} ${route.url}`);
    const check = async (request: FastifyRequest, reply: FastifyReply) => {
      const params = (request.params ?? {}) as Record<string, string | undefined>;
      let bookingId = params.bookingId ?? (BOOKING_ROUTE.test(route.url) ? params.id : undefined);
      if (!bookingId && SESSION_ROUTE.test(route.url) && params.id) {
        const session = await db.workspaceSession.findUnique({ where: { id: params.id }, select: { bookingId: true } });
        bookingId = session?.bookingId;
      }
      // Unknown booking or session: let the handler answer (it authenticates and
      // returns its own 404/409); it cannot create or start anything without a
      // booking that exists.
      if (!bookingId) return;
      const booking = await db.booking.findUnique({ where: { id: bookingId }, select: { id: true, buyerId: true, listing: { select: { ownerId: true } } } });
      if (!booking) return;
      try {
        await db.$transaction(tx => assertBookingStillAdmitted(tx, bookingId));
      } catch (error) {
        if (!(error instanceof AdmissionDeniedError)) throw error;
        request.log.warn({ bookingId, route: route.url, reasons: error.reasons }, 'admission_denied');
        // The refusal and its reasons are only told to the renter or the host of the
        // booking; anyone else learns nothing about it, not even that it exists.
        const userId = await caller(request);
        if (!userId) return reply.code(401).send({ error: 'authentication_required' });
        if (userId !== booking.buyerId && userId !== booking.listing.ownerId) return reply.code(404).send({ error: 'booking_not_found' });
        return reply.code(403).send({ error: 'admission_denied', reasons: publicReasons(error.reasons) });
      }
    };
    const existing = route.preHandler ? (Array.isArray(route.preHandler) ? route.preHandler : [route.preHandler]) : [];
    route.preHandler = [check, ...existing];
  });
  return { guardedRoutes: () => [...guarded] };
}
