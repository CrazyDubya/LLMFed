import { Link } from 'react-router-dom';

/** A wrestler's name that opens their page: record, titles, best matches and rivals. */
export default function WrestlerLink({ id, name, className }: { id: string; name: string; className?: string }) {
  return (
    <Link to={`/wrestlers/${encodeURIComponent(id)}`} className={`hover:underline ${className ?? ''}`}>
      {name}
    </Link>
  );
}
