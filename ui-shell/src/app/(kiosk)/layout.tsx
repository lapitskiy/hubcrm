"use client";

import KeycloakGate from "@/components/auth/KeycloakGate";
import React from "react";

export default function KioskLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <KeycloakGate>
      <div className="min-h-screen w-full bg-white dark:bg-gray-900 text-xl">
        {children}
      </div>
    </KeycloakGate>
  );
}
