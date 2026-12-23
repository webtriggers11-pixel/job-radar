import { NextResponse, type NextRequest } from "next/server";

// Without a session cookie, send dashboard pages straight to /login on the server,
// so the login form shows at once instead of after a check in the browser.
// The cookie is only looked for here; the API checks its signature on every call.
const COOKIE = "ja_session";

export function proxy(request: NextRequest) {
  if (!request.cookies.has(COOKIE)) {
    return NextResponse.redirect(new URL("/login", request.url));
  }
  return NextResponse.next();
}

export const config = {
  // Everything except the login page, the API, Next.js files and the favicon.
  matcher: ["/((?!login|api|_next/static|_next/image|favicon.ico).*)"],
};
