import React from "react";
import { createRoot } from "react-dom/client";
import "leaflet/dist/leaflet.css";
import "./styles.css";
import App from "./App.jsx";

// Clerk integration – graceful fallback if key is missing or placeholder
const CLERK_KEY = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY || "";
const hasClerk = CLERK_KEY && !CLERK_KEY.includes("REPLACE_WITH");

async function bootstrap() {
  if (hasClerk) {
    try {
      const { ClerkProvider } = await import("@clerk/clerk-react");
      createRoot(document.getElementById("root")).render(
        <React.StrictMode>
          <ClerkProvider publishableKey={CLERK_KEY} afterSignOutUrl="/">
            <App clerkEnabled />
          </ClerkProvider>
        </React.StrictMode>
      );
      return;
    } catch (err) {
      console.warn("Clerk failed to load, running without auth:", err.message);
    }
  }
  // No Clerk key – run without auth
  createRoot(document.getElementById("root")).render(
    <React.StrictMode>
      <App clerkEnabled={false} />
    </React.StrictMode>
  );
}

bootstrap();
