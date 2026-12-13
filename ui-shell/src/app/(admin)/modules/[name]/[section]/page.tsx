import ModuleSectionDetails from "@/components/modules/ModuleSectionDetails";
import React from "react";

export default async function ModuleSectionPage({
  params,
}: {
  params: Promise<{ name: string; section: string }>;
}) {
  const { name, section } = await params;
  return <ModuleSectionDetails name={name} section={section} />;
}

