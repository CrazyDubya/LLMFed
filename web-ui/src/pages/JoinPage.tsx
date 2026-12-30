import { Link, useParams } from 'react-router';
import InviteJoin from '../components/InviteJoin';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { PageShell } from '../components/ui';

/** Where an invite link lands: /join/<code>. */
export default function JoinPage() {
  useDocumentTitle('Join World');
  const { code = '' } = useParams();
  return (
    <PageShell mainClassName="p-4 sm:p-8">
      <div className="max-w-xl mx-auto space-y-6">
        <div className="flex items-center justify-between gap-3">
          <h1 className="text-2xl sm:text-3xl font-bold text-amber-400">Join a world</h1>
          <Link to="/setup" className="text-sm text-gray-400 hover:text-gray-200">Your worlds</Link>
        </div>
        <section className="bg-panel rounded-lg p-6 border border-gray-800">
          <InviteJoin code={code} />
        </section>
      </div>
    </PageShell>
  );
}
