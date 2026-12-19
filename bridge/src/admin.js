// The admin dashboard page. The real file is private (citrello/citrello-private: server/admin.js) and replaces this one
// when mcp.citrello.app is deployed. The numbers themselves are at /admin/stats (with the admin key) either way.
export function admin() {
  return new Response("The dashboard isn't part of this copy of the Citrello server. Its numbers: /admin/stats (admin key).",
                      { status: 404, headers: { "Content-Type": "text/plain; charset=utf-8", "X-Robots-Tag": "noindex" } });
}
