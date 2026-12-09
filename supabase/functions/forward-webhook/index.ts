import { createHandlers } from '../_shared/forward.mjs';
Deno.serve(createHandlers(Deno.env.toObject()).webhook);
