// The database accepts 15 connections in all. Prisma opens up to twice the number of processors plus one, by itself: on a
// large machine one server took them all, and the next version could not start (27 December 2026). During an update the
// old server, the new one and its migrations run together, so each keeps to a small share. A limit in the URL wins.
export function limitedDatabaseUrl(url: string, connections = 5): string {
  const parsed = new URL(url);
  if (!parsed.searchParams.has('connection_limit')) parsed.searchParams.set('connection_limit', String(connections));
  return parsed.toString();
}
