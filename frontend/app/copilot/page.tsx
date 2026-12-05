"use client";

import { Suspense } from "react";
import { Copilot } from "@/components/Copilot";

export default function CopilotPage() {
  // useSearchParams (for ?q=) needs a Suspense boundary in the App Router.
  return <Suspense><Copilot /></Suspense>;
}
