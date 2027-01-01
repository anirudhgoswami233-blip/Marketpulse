import { getImageProps } from "next/image";

import desktop from "./markets-desktop-dark.webp";
import phone from "./markets-phone-dark.webp";

const ALT = "The MarketPulse markets page: regional indices, exchange status, sector heatmap and top movers";

/** Real screenshots of the live /markets page, signed out, in dark mode. Update the date below when retaking them. */
export function Screenshot() {
  // Already compressed, so served as they are. The browser downloads only the one for the visitor's screen.
  const { props } = getImageProps({ src: desktop, alt: ALT, unoptimized: true, loading: "eager" });
  return (
    <figure>
      <div className="lp-stage">
        <Pulse />
        <div className="lp-enter lp-late-4">
          <div className="lp-shot" data-tilt>
            <picture>
              <source media="(max-width: 800px)" srcSet={phone.src} width={phone.width} height={phone.height} />
              {/* eslint-disable-next-line jsx-a11y/alt-text -- alt comes from getImageProps */}
              <img {...props} />
            </picture>
          </div>
        </div>
      </div>
      <figcaption className="lp-caption">Real screenshot from 1 January 2027. Prices have changed since.</figcaption>
    </figure>
  );
}

function Pulse() {
  return (
    <svg className="lp-pulse" viewBox="0 0 1440 400" preserveAspectRatio="none" aria-hidden>
      <path d="M0 250H250L285 250 305 215 325 250H395L420 285 455 60 495 360 525 250H640L665 225 690 250H905L930 285 965 40 1005 370 1035 250H1150L1175 220 1200 250H1440" />
    </svg>
  );
}
