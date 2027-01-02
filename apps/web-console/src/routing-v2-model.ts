export type NumberSource = "original" | "normalized";
export type NumberFilter = { source: NumberSource } & (
  | { kind: "any" }
  | { kind: "exact" | "prefix"; value: string }
  | { kind: "length"; minimum: number; maximum: number }
  | { kind: "regex"; pattern: string }
);
type NumberOperation =
  | { kind: "keep" }
  | { kind: "affix"; strip: number; prepend: string; append: string }
  | { kind: "replace_prefix"; prefix: string; value: string }
  | { kind: "replace"; value: string }
  | { kind: "regex"; expression: string };
export type NumberManipulation = { source: NumberSource } & NumberOperation;
export type EgressLegPolicy =
  | { mode: "inherit" }
  | { mode: "replace"; manipulation: NumberManipulation }
  | { mode: "compose"; manipulation: NumberOperation };
export type EgressNumberPolicy = Partial<Record<"a" | "b", EgressLegPolicy>>;
export type NumberPolicy = { filter: NumberFilter; manipulation: NumberManipulation };
export type RouteTarget = { trunk: string } | { group: string };
export type Failover =
  | { mode: "inherit" | "disabled" }
  | { mode: "override"; retries: number; responses: number[] };
export type RoutingRoute = {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  priority: number;
  period: { starts_at?: string; ends_at?: string };
  direction: "inbound" | "outbound";
  inbound: string;
  target: RouteTarget;
  media_profile: string;
  failover?: Failover;
  a: NumberPolicy;
  b: NumberPolicy;
};

type SIPTransport = "udp" | "tcp" | "tls";
export const transcodingEngineLabels = {
  standard: "STANDARD ENGINE",
  luminor_optimized: "LUMINOR OPTIMIZED ENGINE",
} as const;
export type TranscodingEngine = keyof typeof transcodingEngineLabels;
export type VoipMode = "bridge" | "pass_through" | "transcoding";
export type EffectiveVoip = {
  allowed_codecs: string[];
  preferred_codecs: string[];
  transcode_to: string | null;
  automatic_fallbacks?: { source: string; target: string }[];
};
export type MediaProfile = {
  caller: "rtp" | "sdes";
  callee: "rtp" | "sdes";
  allowed_codecs?: string[];
  preferred_codecs?: string[];
  telephone_event?: boolean;
  strict_rtp_payloads?: boolean;
  transcode_to?: string;
  sip_info_to_rtp?: boolean;
  rtp_to_sip_info?: boolean;
  dtmf_info_leg?: "caller" | "callee";
  transcoding_engine?: TranscodingEngine;
};

export type Profile = Record<string, unknown> & {
  voip_mode?: VoipMode;
  trunks: { id: string; direction: "inbound" | "outbound"; transport?: SIPTransport; voip_profile?: string; media_interface?: string }[];
  routes?: { inbound: string; number?: string; prefix?: string; outbound?: string; route_group?: string }[];
  route_groups?: Record<string, {
    strategy: "priority" | "least_cost" | "weighted";
    availability?: "static" | "probe";
    members: { trunk: string; enabled?: boolean; tariffs?: unknown[]; media_profile?: string }[];
  }>;
  trunk_pairs?: Record<string, { ingress: string; egress: string }>;
  media_profiles?: Record<string, MediaProfile>;
  routing_v2?: { routes: RoutingRoute[] };
  egress_number_policies?: Record<string, EgressNumberPolicy>;
};

export function isNapVoipProfile(profile: MediaProfile) {
  return profile.caller === "rtp" && profile.callee === "rtp" && !!profile.allowed_codecs?.length &&
    !profile.transcode_to && profile.telephone_event !== false && !profile.strict_rtp_payloads &&
    !profile.dtmf_info_leg && !profile.sip_info_to_rtp && !profile.rtp_to_sip_info &&
    profile.transcoding_engine !== "luminor_optimized";
}

export function hasRC2Media(profile: Profile) {
  return Object.values(profile.media_profiles ?? {}).some(({ transcoding_engine }) => transcoding_engine !== undefined);
}

export const retryableResponses = [408, 500, 502, 503, 504];
export const maxRoutes = 256;
export const maxLength = (source: NumberSource) => source === "original" ? 40 : 21;
export const targetName = (target: RouteTarget) => "trunk" in target ? target.trunk : target.group;
export const targetKind = (target: RouteTarget) => "trunk" in target ? "trunk" : "group";

export function newRoute(): RoutingRoute {
  const number: NumberPolicy = {
    filter: { source: "original", kind: "any" },
    manipulation: { source: "original", kind: "keep" },
  };
  return {
    id: "", name: "", description: "", enabled: false, priority: 100,
    period: {}, direction: "outbound", inbound: "", target: { trunk: "" },
    media_profile: "", a: number, b: number,
  };
}

export function getRouteOptions(profile: Profile, inbound: string) {
  const transport = profile.trunks.find(({ id }) => id === inbound)?.transport ?? "udp";
  const paired = Object.values(profile.trunk_pairs ?? {}).find((pair) => pair.ingress === inbound)?.egress;
  const egresses = profile.trunks.filter((trunk) =>
    trunk.id !== paired && trunk.direction === "outbound" && (trunk.transport ?? "udp") === transport);
  const permitsMedia = (media: MediaProfile) =>
    (!profile.voip_mode || !media.transcode_to) &&
    (transport === "tls" || (media.caller !== "sdes" && media.callee !== "sdes"));
  const egressIds = new Set(egresses.map(({ id }) => id));
  return {
    egresses,
    groups: Object.entries(profile.route_groups ?? {}).filter(([, group]) =>
      group.members.filter(({ enabled }) => enabled !== false).every(({ trunk, media_profile }) => {
        const media = media_profile ? profile.media_profiles?.[media_profile] : undefined;
        return egressIds.has(trunk) && (!media || permitsMedia(media));
      })),
    media: Object.entries(profile.media_profiles ?? {}).filter(([, media]) => permitsMedia(media)),
  };
}

function escapeNumber(value: string) {
  return value.replace(/[+().]/g, (char) => `\\${char}`);
}

export function equivalentFilter(filter: NumberFilter) {
  if (filter.kind === "regex") return filter.pattern;
  if (filter.kind === "any") return `^.{1,${maxLength(filter.source)}}$`;
  if (filter.kind === "length") {
    const limits = filter.minimum === filter.maximum ? filter.minimum : `${filter.minimum},${filter.maximum}`;
    return `^.{${limits}}$`;
  }
  const escaped = escapeNumber(filter.value);
  return `^${escaped}${filter.kind === "prefix" ? ".*" : ""}$`;
}

export function equivalentManipulation(rule: NumberManipulation) {
  const limit = maxLength(rule.source);
  switch (rule.kind) {
    case "keep": return `/^(.{1,${limit}})$/$1/`;
    case "affix": return rule.strip === 0 ? `/^(.{1,${limit}})$/${rule.prepend}$1${rule.append}/` : null;
    case "replace_prefix": return rule.prefix ? `/^${escapeNumber(rule.prefix)}(.*)$/${rule.value}$1/` : null;
    case "replace": return rule.value ? `/^.{1,${limit}}$/${rule.value}/` : null;
    case "regex": return null;
  }
}

export function containsRegex(route: RoutingRoute) {
  return [route.a, route.b].some(({ filter, manipulation }) =>
    filter.kind === "regex" || manipulation.kind === "regex");
}

export function asUTC(value: string) {
  return value ? `${value.length === 16 ? `${value}:00` : value}Z` : undefined;
}
