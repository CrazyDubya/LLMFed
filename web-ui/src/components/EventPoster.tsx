import { forwardRef } from 'react';
import type { PosterData } from '../api/client';
import { POSTER_COLORS, POSTER_SIZE } from '../utils/poster';
import { FaceDrawing } from './Face';

const FONT = "Impact, 'Haettenschweiler', 'Arial Narrow Bold', 'Arial Narrow', sans-serif";
const BODY = "Georgia, 'Times New Roman', serif";

function fit(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

function longDate(iso: string): string {
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' }).toUpperCase();
}

const FACES = 140; // how much taller the poster is with the main event's faces on it

/** An event poster drawn from the card. Everything on it is drawn, so it needs nothing but the card. */
const EventPoster = forwardRef<SVGSVGElement, { poster: PosterData }>(function EventPoster({ poster }, ref) {
  const { width } = POSTER_SIZE;
  const faces = (poster.main_event_faces ?? []).slice(0, 6);
  const room = faces.length > 0 ? FACES : 0;
  const height = POSTER_SIZE.height + room;
  const side = Math.min(FACES, (width - 96) / Math.max(1, faces.length));
  const c = POSTER_COLORS;
  const [first, ...rest] = poster.main_event;
  const second = rest.join(' & ');
  const headline = fit(poster.headline.toUpperCase(), 28);
  return (
    <svg ref={ref} xmlns="http://www.w3.org/2000/svg" viewBox={`0 0 ${width} ${height}`} role="img"
      aria-label={`Poster for ${poster.headline}`} className="w-full h-auto max-w-md">
      <rect width={width} height={height} fill={c.ink} />
      <rect x={24} y={24} width={width - 48} height={height - 48} fill="none" stroke={c.cream} strokeWidth={3} />
      {poster.federation && (
        <text x={width / 2} y={78} textAnchor="middle" fill={c.rust} fontFamily={FONT} fontSize={30} letterSpacing={6}>
          {fit(poster.federation.toUpperCase(), 30)} PRESENTS
        </text>
      )}
      <rect x={48} y={100} width={width - 96} height={120} fill={c.cream} />
      <text x={width / 2} y={185} textAnchor="middle" fill={c.ink} fontFamily={FONT} fontSize={72}
        textLength={headline.length > 12 ? width - 130 : undefined} lengthAdjust="spacingAndGlyphs">
        {headline}
      </text>

      {room > 0 && (
        <g data-testid="poster-faces">
          {faces.map((who, i) => (
            <svg key={who.seed} x={width / 2 + (i - faces.length / 2) * side} y={226 + room - side} width={side} height={side} viewBox="0 0 100 100">
              <FaceDrawing who={who} />
            </svg>
          ))}
        </g>
      )}
      <g transform={`translate(0 ${room})`}>
      {first ? (
        <g>
          {poster.main_event_title && (
            <text x={width / 2} y={275} textAnchor="middle" fill={c.rust} fontFamily={FONT} fontSize={26} letterSpacing={3}>
              {fit(poster.main_event_title.toUpperCase(), 34)}
            </text>
          )}
          <text x={width / 2} y={345} textAnchor="middle" fill={c.cream} fontFamily={FONT} fontSize={58}>
            {fit(first.toUpperCase(), 18)}
          </text>
          {second && (
            <>
              <text x={width / 2} y={400} textAnchor="middle" fill={c.rust} fontFamily={FONT} fontSize={40}>VS</text>
              <text x={width / 2} y={460} textAnchor="middle" fill={c.cream} fontFamily={FONT} fontSize={58}>
                {fit(second.toUpperCase(), 18)}
              </text>
            </>
          )}
        </g>
      ) : (
        <text x={width / 2} y={380} textAnchor="middle" fill={c.cream} fontFamily={FONT} fontSize={44}>CARD TO BE ANNOUNCED</text>
      )}

      {poster.undercard.length > 0 && (
        <g>
          <rect x={48} y={500} width={width - 96} height={34 + poster.undercard.length * 30} fill={c.cream} />
          <text x={width / 2} y={526} textAnchor="middle" fill={c.rust} fontFamily={FONT} fontSize={20} letterSpacing={4}>
            ALSO ON THE CARD
          </text>
          {poster.undercard.map((line, i) => (
            <text key={i} x={width / 2} y={558 + i * 30} textAnchor="middle" fill={c.ink} fontFamily={BODY} fontSize={20}>
              {fit(line, 46)}
            </text>
          ))}
        </g>
      )}

      {poster.result && (
        <g transform={`rotate(-8 ${width - 150} 300)`}>
          <rect x={width - 260} y={270} width={220} height={52} fill={c.rust} />
          <text x={width - 150} y={305} textAnchor="middle" fill={c.cream} fontFamily={FONT} fontSize={24}>
            {fit(poster.result.toUpperCase(), 18)}
          </text>
        </g>
      )}

      </g>

      <text x={width / 2} y={height - 92} textAnchor="middle" fill={c.cream} fontFamily={FONT} fontSize={26} letterSpacing={2}>
        {longDate(poster.date)}
      </text>
      {poster.venue && (
        <text x={width / 2} y={height - 58} textAnchor="middle" fill={c.muted} fontFamily={BODY} fontSize={20}>
          {fit(poster.venue, 48)}
        </text>
      )}
    </svg>
  );
});

export default EventPoster;
