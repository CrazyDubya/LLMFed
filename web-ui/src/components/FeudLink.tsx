import { Link } from 'react-router-dom';

/** A storyline's title that opens its feud timeline and previously-on packages. */
export default function FeudLink({ id, name, className }: { id: string; name: string; className?: string }) {
  return (
    <Link to={`/feuds/${encodeURIComponent(id)}`} className={`hover:underline ${className ?? ''}`}>
      {name}
    </Link>
  );
}
