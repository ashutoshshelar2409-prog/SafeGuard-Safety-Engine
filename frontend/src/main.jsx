import React from "react";
import { createRoot } from "react-dom/client";
import { ClerkProvider } from "@clerk/react";
import "leaflet/dist/leaflet.css";
import "./styles.css";
import App from "./App.jsx";

const CLERK_KEY = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY || "";
const hasClerk = Boolean(CLERK_KEY && !CLERK_KEY.includes("REPLACE_WITH"));

const root = createRoot(document.getElementById("root"));
if (hasClerk) {
  root.render(
    <React.StrictMode>
      <ClerkProvider publishableKey={CLERK_KEY} afterSignOutUrl="/">
        <App clerkEnabled />
      </ClerkProvider>
    </React.StrictMode>
  );
} else {
  root.render(
    <React.StrictMode>
      <App clerkEnabled={false} />
    </React.StrictMode>
  );
}
