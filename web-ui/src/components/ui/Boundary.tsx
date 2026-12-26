import { Component, Suspense, type ReactNode } from 'react';
import { Skeleton } from './Skeleton';

interface BoundaryProps {
  /** What this part of the page is, as it reads in "Something went wrong showing …". */
  name: string;
  /** A whole screen gets a bigger message with a way home. */
  screen?: boolean;
  children: ReactNode;
}

/**
 * Keeps one broken part of a page from blanking the rest. When something inside
 * throws while drawing, a short note with a retry takes its place.
 */
export class Boundary extends Component<BoundaryProps, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown) {
    console.error(`Something went wrong showing ${this.props.name}`, error);
  }

  retry = () => this.setState({ failed: false });

  render() {
    const { name, screen, children } = this.props;
    if (!this.state.failed) {
      return <Suspense fallback={<Skeleton className={screen ? 'p-6' : 'p-4'} label={`Loading ${name}`} />}>{children}</Suspense>;
    }
    const note = (
      <div role="alert" className="rounded-lg border border-red-900 bg-panel p-4 text-sm text-gray-300">
        <p>Something went wrong showing {name}. {screen ? 'Your game is safe.' : 'The rest of the page still works.'}</p>
        <button type="button" onClick={this.retry} className="mt-2 underline text-amber-400 hover:text-amber-300">
          Try again
        </button>
        {screen && <a href="/play" className="ml-4 underline text-amber-400 hover:text-amber-300">Back to your game</a>}
      </div>
    );
    return screen ? <main className="mx-auto min-h-screen max-w-xl bg-surface p-6">{note}</main> : note;
  }
}
