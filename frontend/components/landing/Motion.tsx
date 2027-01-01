"use client";

import { useEffect } from "react";

const COUNT_MS = 1500;

/**
 * Adds scroll motion to the static landing page. The HTML is complete and visible without it: an element is only hidden
 * here, by this script, while it's still below the screen. So with JavaScript off, blocked or slow, nothing is missing.
 *
 *  - [data-reveal]  fades in when scrolled to; [data-count] numbers inside it count up, .lp-grow bars grow
 *  - [data-tilt]    the screenshot, which lies flat as it scrolls into place
 *  - [data-glow]    cards with a light that follows the pointer
 */
export function Motion() {
  useEffect(() => {
    const root = document.querySelector<HTMLElement>(".landing");
    if (!root || typeof IntersectionObserver === "undefined") return;
    const stops = [followPointer(root)];
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      stops.push(revealOnScroll(root), tiltOnScroll(root));
    }
    return () => stops.forEach((stop) => stop());
  }, []);
  return null;
}

function revealOnScroll(root: HTMLElement): () => void {
  const waiting = [...root.querySelectorAll<HTMLElement>("[data-reveal]")].filter(
    (element) => element.getBoundingClientRect().top > window.innerHeight,
  );
  for (const element of waiting) element.classList.add("lp-waiting");
  const observer = new IntersectionObserver(
    (entries) => {
      for (const { isIntersecting, target } of entries) {
        if (!isIntersecting) continue;
        observer.unobserve(target);
        target.classList.add("lp-revealing");
        target.classList.remove("lp-waiting");
        target.querySelectorAll<HTMLElement>("[data-count]").forEach(countUp);
      }
    },
    { threshold: 0.15 },
  );
  for (const element of waiting) observer.observe(element);
  return () => {
    observer.disconnect();
    for (const element of waiting) element.classList.remove("lp-waiting");
  };
}

/** Counts up to the number already in the text, keeping whatever surrounds it ("$100,000", "12 years", "164.4%"). */
function countUp(element: HTMLElement): void {
  const text = element.firstChild;
  const final = text?.nodeValue ?? "";
  const match = /[\d,]+(\.\d+)?/.exec(final);
  if (!text || !match) return;
  const end = Number(match[0].replaceAll(",", ""));
  const digits = match[1] ? match[1].length - 1 : 0;
  const format = new Intl.NumberFormat("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const start = performance.now();
  const step = () => {
    const progress = Math.min(1, (performance.now() - start) / COUNT_MS);
    const value = end * (1 - (1 - progress) ** 4);
    text.nodeValue = progress < 1 ? final.replace(match[0], format.format(value)) : final;
    if (progress < 1 && element.isConnected) requestAnimationFrame(step);
  };
  step();
}

function tiltOnScroll(root: HTMLElement): () => void {
  const element = root.querySelector<HTMLElement>("[data-tilt]");
  const stage = element?.closest(".lp-stage");
  if (!element || !stage) return () => {};
  let frame = 0;
  const update = () => {
    frame = 0;
    const view = window.innerHeight;
    // 1 (tilted) near the bottom of the screen, 0 (flat) once it's close to the top. The stage itself never moves.
    const top = stage.getBoundingClientRect().top;
    const tilt = Math.max(0, Math.min(1, (top - view * 0.18) / (view * 0.6)));
    element.style.setProperty("--tilt", tilt.toFixed(3));
  };
  const schedule = () => {
    frame ||= requestAnimationFrame(update);
  };
  update();
  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule);
  return () => {
    cancelAnimationFrame(frame);
    window.removeEventListener("scroll", schedule);
    window.removeEventListener("resize", schedule);
  };
}

function followPointer(root: HTMLElement): () => void {
  const onMove = (event: PointerEvent) => {
    const card = (event.target as Element).closest<HTMLElement>("[data-glow]");
    if (!card) return;
    const box = card.getBoundingClientRect();
    card.style.setProperty("--x", `${event.clientX - box.left}px`);
    card.style.setProperty("--y", `${event.clientY - box.top}px`);
  };
  root.addEventListener("pointermove", onMove, { passive: true });
  return () => root.removeEventListener("pointermove", onMove);
}
