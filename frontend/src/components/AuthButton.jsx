import React from "react";
import { SignInButton, UserButton, useUser } from "@clerk/react";

function ClerkAuthInner() {
  const { isSignedIn } = useUser();

  if (!isSignedIn) {
    return (
      <SignInButton mode="modal">
        <button type="button" className="pill-btn" title="Sign in">
          Sign in
        </button>
      </SignInButton>
    );
  }

  return <UserButton afterSignOutUrl="/" />;
}

/**
 * AuthButton – shows Clerk sign-in or the user avatar when Clerk is enabled.
 */
export default function AuthButton({ clerkEnabled }) {
  if (!clerkEnabled) {
    return null;
  }
  return <ClerkAuthInner />;
}
