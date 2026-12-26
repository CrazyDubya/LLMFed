/** Turns a match's play-by-play into what a drawn ring shows, one frame a spot. */

export interface RingSpot {
  attacker?: string | null; defender?: string | null; move: string; move_type: string; description: string;
  reversed: boolean; is_near_fall: boolean; is_finisher: boolean; is_finish: boolean; damage: number;
}
export interface RingPerson { id: string; name: string; team?: number | null }
export type Pose = 'stand' | 'hit' | 'down' | 'fly' | 'hold' | 'pin' | 'win' | 'apron';
export interface Figure { id: string; x: number; y: number; pose: Pose; facing: 1 | -1 }
export interface Frame { caption: string; figures: Figure[]; big: boolean }

/** The mat, in drawing units. Figures stay inside it; the people waiting stand on its edges. */
export const RING = { left: 90, right: 410, top: 110, bottom: 250 } as const;

const FLYING = /aerial|high_risk|dive|top_rope|springboard/;
const HOLDING = /submission|hold|technical|grapple/;

/** The same match always plays the same way: a place on the mat picked from the spot's own number. */
function place(step: number): [number, number] {
  const spin = (n: number) => { const v = Math.sin(n * 12.9898) * 43758.5453; return v - Math.floor(v); };
  return [
    RING.left + 70 + spin(step + 1) * (RING.right - RING.left - 140),
    RING.top + 45 + spin(step + 101) * (RING.bottom - RING.top - 65),
  ];
}

function poses(spot: RingSpot): [Pose, Pose] {
  if (spot.is_finish || spot.is_near_fall) return ['pin', 'down'];
  if (FLYING.test(spot.move_type)) return ['fly', 'down'];
  if (HOLDING.test(spot.move_type)) return ['hold', 'hold'];
  return ['hit', spot.is_finisher || spot.damage >= 8 ? 'down' : 'stand'];
}

/** Every frame of the match: the opening, then one a spot. People not in a spot wait outside the ropes. */
export function ringFrames(spots: RingSpot[], people: RingPerson[]): Frame[] {
  const known = new Set(people.map(p => p.id));
  const waiting = (busy: string[]): Figure[] => people.filter(p => !busy.includes(p.id)).map((p, i, all) => {
    const right = people.indexOf(p) >= people.length / 2;  // each side waits on its own
    const nth = all.slice(0, i).filter(o => (people.indexOf(o) >= people.length / 2) === right).length;
    return { id: p.id, x: right ? RING.right + 28 + Math.floor(nth / 2) * 24 : RING.left - 28 - Math.floor(nth / 2) * 24,
      y: nth % 2 ? 262 : 100, pose: 'apron', facing: right ? -1 : 1 };
  });
  const starters = people.length === 2 || people.length === 3 ? people : [people[0], people[Math.floor(people.length / 2)]].filter(Boolean);
  const frames: Frame[] = [{
    caption: 'The bell rings.', big: false,
    figures: [...starters.map((p, i): Figure => ({
      id: p.id, x: starters.length === 1 ? 250 : RING.left + 80 + i * ((RING.right - RING.left - 160) / (starters.length - 1)),
      y: 190, pose: 'stand', facing: i === 0 ? 1 : -1 })), ...waiting(starters.map(p => p.id))],
  }];
  spots.forEach((spot, step) => {
    const a = spot.attacker, d = spot.defender;
    if (!a || !known.has(a)) {
      frames.push({ ...frames[frames.length - 1], caption: spot.description, big: spot.is_finish });
      return;
    }
    const [x, y] = place(step);
    const [ap, dp] = poses(spot);
    const side: 1 | -1 = step % 2 ? -1 : 1;
    const gap = ap === 'pin' || ap === 'hold' ? 16 : ap === 'fly' ? 22 : 40;
    const figures: Figure[] = [{ id: a, x: x - side * gap / 2, y: ap === 'fly' ? y - 34 : y, pose: ap, facing: side }];
    if (d && d !== a && known.has(d)) figures.push({ id: d, x: x + side * gap / 2, y, pose: dp, facing: side === 1 ? -1 : 1 });
    frames.push({ caption: spot.description, big: spot.is_finish || spot.is_finisher || spot.is_near_fall,
      figures: [...figures, ...waiting(figures.map(f => f.id))] });
    if (spot.is_finish && step === spots.length - 1) {
      const last = frames[frames.length - 1];
      const name = people.find(p => p.id === a)?.name ?? 'The winner';
      frames.push({ caption: `${name}'s hand is raised.`, big: true,
        figures: last.figures.map(f => f.id === a ? { ...f, pose: 'win', y: f.y - 6 } : f) });
    }
  });
  return frames;
}
