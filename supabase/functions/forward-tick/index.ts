import { createHandlers } from '../_shared/forward.mjs';
const handlers = createHandlers(Deno.env.toObject());
Deno.serve(request => new URL(request.url).pathname.endsWith('/setup')
  ? handlers.configure(request) : handlers.tick(request));
