"use client";

import { useRef } from "react";
import { cookie } from "./api";

/** The static page cannot contain the CSRF token, so the form reads it from the cookie. */
export function SignOut() {
  const token = useRef<HTMLInputElement>(null);
  return (
    <form method="post" action="/accounts/logout/" onSubmit={() => (token.current!.value = cookie("csrftoken"))}>
      <input ref={token} type="hidden" name="csrfmiddlewaretoken" />
      <button type="submit" className="link">
        Sign out
      </button>
    </form>
  );
}
