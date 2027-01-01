import "./Screenshot.css";

/** Update the date when the images are retaken (live /markets, signed out, both themes, desktop and phone width). */
const TAKEN = "1 January 2027";

export function Screenshot() {
  return (
    <figure className="mx-auto max-w-sm sm:max-w-none">
      <div
        role="img"
        aria-label="The markets page: index funds by region with prices and daily changes, and which exchanges are open."
        className="landing-shot w-full rounded-md border border-border"
      />
      <figcaption className="mt-1.5 text-xs text-muted">
        Real screenshot of the markets page, taken {TAKEN}. Prices have changed since.
      </figcaption>
    </figure>
  );
}
