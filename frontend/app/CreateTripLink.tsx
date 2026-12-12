"use client";

import type { ReactNode } from "react";
import { serializeWorkspaceRoute } from "../../shared/trip-navigation-route/index.js";
import { buildTripPreviewFrameSrc } from "../../shared/tripsync-preview-contract.js";
import SessionAwareLink from "./SessionAwareLink";

const workspaceCreatePath = serializeWorkspaceRoute({ kind: "create-trip" });
const workspaceCreateHref = buildTripPreviewFrameSrc(workspaceCreatePath);
const createTripFallbackHref = `/signup?next=${encodeURIComponent(workspaceCreateHref)}`;

type CreateTripLinkProps = {
  label: string;
  children?: ReactNode;
  className?: string;
  onClick?: () => void;
};

export default function CreateTripLink({
  label,
  children,
  className,
  onClick,
}: CreateTripLinkProps) {
  return (
    <SessionAwareLink
      className={className}
      fallbackHref={createTripFallbackHref}
      fallbackLabel={label}
      signedInHref={workspaceCreateHref}
      signedInLabel={label}
      onClick={onClick}
    >
      {children}
    </SessionAwareLink>
  );
}
