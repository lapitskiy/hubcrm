import ModuleDetails from "@/components/modules/ModuleDetails";
import React from "react";

export default async function ModuleDetailsPage({ params }: { params: Promise<{ name: string }> }) {
  const { name } = await params;
  return <ModuleDetails name={name} />;
}

