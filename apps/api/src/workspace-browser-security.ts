import type { FastifyInstance } from 'fastify';
import { rewriteWorkspaceLocation } from './workspace-gateway-transport.js';

/**
 * VS Code's browser runtime uses inline bootstrap/style blocks, dynamic
 * evaluation and blob-backed workers. The API-wide Helmet CSP is deliberately
 * stricter and must not be applied to the authenticated code-server gateway.
 *
 * Keep this policy scoped to renter workspace documents only. Agent routes,
 * JSON APIs and the rest of GPUbnb continue to use the global Helmet policy.
 */
export const WORKSPACE_BROWSER_CSP = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' blob:",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob: https:",
  "font-src 'self' data: blob:",
  "connect-src 'self' https: wss:",
  "worker-src 'self' blob:",
  "child-src 'self' blob:",
  "frame-src 'self' blob:",
  "media-src 'self' data: blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "frame-ancestors 'none'",
  "form-action 'self'",
].join('; ');

// The editor runs its web extensions and its previews (README, images) in inner pages of its
// own. Only those may be framed, and only by the editor's own origin.
const EDITOR_INNER_PAGE = /^\/workspace-gateway\/[^/]+\/stable-[a-f0-9]{40}\/static\/out\/vs\/workbench\/(services\/extensions\/worker\/webWorkerExtensionHostIframe|contrib\/webview\/browser\/pre\/(?:index|fake))\.html$/;
// Previews name the space's own files under this address; the editor's service worker
// answers it from the space.
const PREVIEW_FILES = 'https://*.vscode-resource.vscode-cdn.net';

export const workspaceBrowserCsp = (url: string): string => {
  const page = EDITOR_INNER_PAGE.exec(url.split('?', 1)[0]!)?.[1];
  if (!page) return WORKSPACE_BROWSER_CSP;
  const framed = WORKSPACE_BROWSER_CSP.replace("frame-ancestors 'none'", "frame-ancestors 'self'");
  return page.startsWith('contrib/webview/') ? framed.replace(/(script-src|style-src|font-src|media-src|base-uri) /g, `$1 ${PREVIEW_FILES} `) : framed;
};

const workspaceSessionIdFromUrl = (url: string): string | null => {
  const path = url.split('?', 1)[0] || '';
  const match = path.match(/^\/workspace-gateway\/([^/]+)(?:\/|$)/);
  return match?.[1] ?? null;
};

export const isWorkspaceBrowserPath = (url: string): boolean => workspaceSessionIdFromUrl(url) !== null;

export const workspaceServiceWorkerScope = (sessionId: string): string =>
  `/workspace-gateway/${encodeURIComponent(sessionId)}/`;

export const registerWorkspaceBrowserSecurity = (app: FastifyInstance): void => {
  app.addHook('onSend', (request, reply, payload, done) => {
    const sessionId = workspaceSessionIdFromUrl(request.url);
    if (sessionId) {
      reply.header('content-security-policy', workspaceBrowserCsp(request.url));
      // code-server serves serviceWorker.js from a nested _static path while the
      // worker needs to control the whole authenticated workspace session prefix.
      // Scope this widening to the renter workspace only; unrelated API/agent
      // responses retain their normal browser security headers.
      reply.header('service-worker-allowed', workspaceServiceWorkerScope(sessionId));
      const location = reply.getHeader('location');
      if (typeof location === 'string') {
        reply.header('location', rewriteWorkspaceLocation(location, sessionId));
      }
    }
    done(null, payload);
  });
};
