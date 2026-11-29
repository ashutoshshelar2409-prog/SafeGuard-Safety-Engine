import React, { Suspense, lazy } from "react";

// Lazy-load the Clerk-specific inner component
const ClerkUI = lazy(() =>
  import("@clerk/clerk-react")
    .then((mod) => ({
      default: function ClerkButtonImpl({ userStats, onShowLeaderboard }) {
        const { useUser, SignInButton, UserButton } = mod;
        return <ClerkButtonCore useUser={useUser} SignInButton={SignInButton} UserButton={UserButton} userStats={userStats} onShowLeaderboard={onShowLeaderboard} />;
      },
    }))
    .catch(() => ({ default: () => null }))
);

function ClerkButtonCore({ useUser, SignInButton, UserButton, userStats, onShowLeaderboard }) {
  const { isSignedIn } = useUser();

  if (!isSignedIn) {
    return (
      <SignInButton mode="modal">
        <button type="button" className="pill-btn" title="Sign in to earn points">
          Sign in
        </button>
      </SignInButton>
    );
  }

  const pts = userStats?.points ?? null;
  const tier = userStats?.tier ?? null;

  return (
    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
      {pts !== null && (
        <button
          type="button"
          className="pill-btn"
          style={{ fontSize: "0.75rem", padding: "4px 10px", gap: 4 }}
          onClick={onShowLeaderboard}
          title={`${tier || "Scout"} · ${pts} pts`}
        >
          🏆 {pts} pts
        </button>
      )}
      <UserButton afterSignOutUrl="/" />
    </div>
  );
}

/**
 * AuthButton – shows Clerk sign-in/sign-up or the user avatar + points.
 * Falls back to a trophy icon if Clerk is not enabled.
 */
export default function AuthButton({ clerkEnabled, userStats, onShowLeaderboard }) {
  if (!clerkEnabled) {
    return (
      <button
        type="button"
        className="avatar-btn"
        title="Leaderboard"
        onClick={onShowLeaderboard}
        aria-label="Open leaderboard"
      >
        🏆
      </button>
    );
  }

  return (
    <Suspense
      fallback={
        <button type="button" className="avatar-btn" onClick={onShowLeaderboard}>
          🏆
        </button>
      }
    >
      <ClerkUI userStats={userStats} onShowLeaderboard={onShowLeaderboard} />
    </Suspense>
  );
}
