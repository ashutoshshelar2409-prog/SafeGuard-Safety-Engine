import React, { useMemo } from "react";
import { createRoot } from "react-dom/client";
import { ClerkProvider, useAuth, useClerk, useUser } from "@clerk/react";
import "leaflet/dist/leaflet.css";
import "./styles.css";
import App from "./App.jsx";

const CLERK_KEY = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY || "";
const hasClerk = Boolean(CLERK_KEY && !CLERK_KEY.includes("REPLACE_WITH"));

const ANON_AUTH = {
  isLoaded: true,
  isSignedIn: false,
  userId: null,
  displayName: "",
  email: "",
  getToken: async () => null,
  openSignIn: null,
};

function ClerkAppBridge() {
  const { isLoaded, isSignedIn, userId, getToken } = useAuth();
  const { user } = useUser();
  const clerk = useClerk();

  const auth = useMemo(() => {
    const email = user?.primaryEmailAddress?.emailAddress || "";
    const displayName =
      user?.fullName ||
      [user?.firstName, user?.lastName].filter(Boolean).join(" ").trim() ||
      user?.username ||
      email;
    return {
      isLoaded,
      isSignedIn: Boolean(isSignedIn),
      userId: userId || null,
      displayName,
      email,
      getToken,
      openSignIn: () => clerk.openSignIn?.({}),
    };
  }, [isLoaded, isSignedIn, userId, getToken, user, clerk]);

  return <App clerkEnabled auth={auth} />;
}

const root = createRoot(document.getElementById("root"));
if (hasClerk) {
  root.render(
    <React.StrictMode>
      <ClerkProvider publishableKey={CLERK_KEY} afterSignOutUrl="/">
        <ClerkAppBridge />
      </ClerkProvider>
    </React.StrictMode>
  );
} else {
  root.render(
    <React.StrictMode>
      <App clerkEnabled={false} auth={ANON_AUTH} />
    </React.StrictMode>
  );
}
