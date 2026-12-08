"use client";

/** Audio-reactive orb: inner ring follows the agent's voice, outer halo the user's mic. */
export function Orb({ agentLevel, micLevel, speaking, live }: { agentLevel: number; micLevel: number; speaking: boolean; live: boolean }) {
  const a = Math.min(1, agentLevel * 6);
  const m = Math.min(1, micLevel * 8);
  return (
    <div className="relative flex h-56 w-56 items-center justify-center">
      <div
        className="absolute inset-0 rounded-full bg-accent-2/10 transition-transform duration-75"
        style={{ transform: `scale(${0.75 + m * 0.35})`, opacity: live ? 0.4 + m * 0.6 : 0.15 }}
      />
      <div
        className="absolute inset-6 rounded-full border border-accent/30 transition-transform duration-75"
        style={{ transform: `scale(${0.9 + a * 0.25})` }}
      />
      <div
        className="relative h-28 w-28 rounded-full transition-all duration-75"
        style={{
          background: live
            ? `radial-gradient(circle at 35% 30%, #eaffb0, #c8f560 45%, #5c8a12 100%)`
            : "radial-gradient(circle at 35% 30%, #3a434d, #1b2127)",
          transform: `scale(${1 + a * 0.18})`,
          boxShadow: live ? `0 0 ${30 + a * 80}px rgba(200,245,96,${0.25 + a * 0.4})` : "none",
        }}
      />
      <span className="label absolute -bottom-2">{!live ? "offline" : speaking ? "agent speaking" : m > 0.08 ? "listening…" : "your turn"}</span>
    </div>
  );
}
