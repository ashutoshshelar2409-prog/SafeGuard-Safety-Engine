import React from "react";
import { SignInButton, UserButton, useUser } from "@clerk/react";
import { Button } from "./ui/Primitives";

function ClerkAuthInner() {
  const { isSignedIn } = useUser();

  if (!isSignedIn) {
    return (
      <SignInButton mode="modal">
        <Button variant="ghost" size="sm" title="Sign in">
          Sign in
        </Button>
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
