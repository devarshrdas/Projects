export interface Game {
  game_id: string;
  display_name: string;
  theme: { accent: string };
  is_active: boolean;
  has_pack: boolean;
}

export interface Progress {
  spoiler_level: number;
  in_game_month: number;
}

export interface Persona {
  id: string;
  name: string;
  arcana: string;
  base_level: number;
}

export interface Fusion {
  kind: "normal" | "triangle" | "rank_shift" | "special";
  result: Persona;
  ingredients: Persona[];
  inheritable_skills: { id: string; name: string; weight: number }[];
}

export type Result =
  | { kind: "fuse"; data: Fusion | null }
  | { kind: "reverse"; data: { persona: Persona | null; recipes: Fusion[]; truncated: boolean } }
  | { kind: "personas"; data: { personas: Persona[] } }
  | { kind: "affinities"; data: { subject: string | null; affinities: Record<string, string> } }
  | { kind: "item"; data: { name: string; kind: string; locations: {
      location: string; method: string; details: string | null;
    }[] } | null }
  | { kind: "social_link"; data: { name: string; arcana: string; entries: {
      rank: number; content: string;
    }[] } | null }
  | { kind: "lore"; data: { source: string; content: string }[] };

export interface ChatResponse {
  message: string;
  results: Result[];
}

export interface Allowance {
  tier: "free" | "pro";
  remaining: number;
  allowed: boolean;
}

export async function api<T>(
  path: string,
  options: { signal?: AbortSignal; token?: string; body?: unknown } = {},
): Promise<T> {
  const response = await fetch(`/api/${path}`, {
    method: options.body === undefined ? "GET" : "POST",
    signal: options.signal,
    cache: "no-store",
    headers: {
      ...(options.token ? { Authorization: `Bearer ${options.token}` } : {}),
      ...(options.body === undefined ? {} : { "Content-Type": "application/json" }),
    },
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const reason = data?.detail;
    throw new Error(
      typeof reason === "string" ? reason :
        response.status === 422 ? "Check the information you entered and try again." :
          "Velvet Room could not complete this request. Try again in a moment.",
    );
  }
  if (data === null) throw new Error("Velvet Room returned an unreadable response.");
  return data as T;
}

export function gamePath(id: string, route: string): string {
  return `games/${encodeURIComponent(id)}/${route}`;
}

export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong. Try again.";
}

export function readableAccent(value: string): string {
  if (!/^#[0-9a-f]{6}$/i.test(value)) return "#9caeff";
  const rgb = [1, 3, 5].map((index) => parseInt(value.slice(index, index + 2), 16));
  const luminosity = rgb.map((channel) => {
    const number = channel / 255;
    return number <= 0.04045 ? number / 12.92 : ((number + 0.055) / 1.055) ** 2.4;
  });
  const luminance = 0.2126 * luminosity[0] + 0.7152 * luminosity[1] + 0.0722 * luminosity[2];
  return luminance >= 0.24 ? value : `color-mix(in srgb, ${value}, white 56%)`;
}
