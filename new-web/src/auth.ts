import { useEffect, useMemo, useState } from "react";

/** The signed-in person, as the rest of the app sees them. Firebase stays behind this type. */
export type AppUser = {
  uid: string;
  email: string | null;
  /** Fetched on every request; the Firebase SDK refreshes it when needed. Never stored. */
  getIdToken: () => Promise<string | null>;
  signOut: () => Promise<void>;
};

/** Dev-only: skips Firebase entirely so the app runs with no Firebase config. */
export const skipLogin = import.meta.env.DEV && import.meta.env.VITE_SKIP_LOGIN === "true";

const devUser: AppUser = {
  uid: "dev",
  email: "dev@localhost",
  getIdToken: async () => null, // No Authorization header; the mock guide needs --allow-anonymous.
  signOut: async () => {},
};

/** `undefined` while loading, `null` when signed out, the user when signed in. */
export function useUser(): AppUser | null | undefined {
  const [firebaseUser, setFirebaseUser] = useState<import("firebase/auth").User | null | undefined>(undefined);

  useEffect(() => {
    if (skipLogin) return;
    let unsubscribe = () => {};
    let cancelled = false;
    // Loaded lazily so Firebase only ships to pages that need a user.
    void Promise.all([import("./firebase"), import("firebase/auth")]).then(([{ auth }, { onAuthStateChanged }]) => {
      if (!cancelled) unsubscribe = onAuthStateChanged(auth, setFirebaseUser);
    }).catch(() => { if (!cancelled) setFirebaseUser(null); });
    return () => { cancelled = true; unsubscribe(); };
  }, []);

  return useMemo(() => {
    if (skipLogin) return devUser;
    if (!firebaseUser) return firebaseUser;
    return {
      uid: firebaseUser.uid,
      email: firebaseUser.email,
      getIdToken: () => firebaseUser.getIdToken(),
      signOut: () => import("firebase/auth").then(({ getAuth, signOut }) => signOut(getAuth())),
    };
  }, [firebaseUser]);
}
