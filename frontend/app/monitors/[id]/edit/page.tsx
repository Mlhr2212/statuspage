"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import AuthGate from "@/components/AuthGate";
import MonitorForm from "@/components/MonitorForm";
import { SkeletonRows } from "@/components/Skeleton";
import { api } from "@/lib/api";
import type { Monitor } from "@/lib/types";

function Edit() {
  const { id } = useParams<{ id: string }>();
  const [monitor, setMonitor] = useState<Monitor | null>(null);
  useEffect(() => {
    api.get<Monitor>(`/monitors/${id}`).then(setMonitor).catch(() => {});
  }, [id]);
  if (!monitor) return <SkeletonRows />;
  return (
    <>
      <h1 className="mb-6 text-xl font-semibold tracking-tight">Edit monitor</h1>
      <MonitorForm existing={monitor} />
    </>
  );
}

export default function EditMonitorPage() {
  return (
    <AuthGate>
      <Edit />
    </AuthGate>
  );
}
