// @vitest-environment jsdom
import { useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { AlignmentBadge, Button, Card, CheckboxList, ConfirmButton, EmptyState, Field, HeatBar, RoleBadge, SectionHeading, Skeleton, Tabs, tabPanelProps } from '.';

afterEach(cleanup);

it('Button defaults to type=button and passes clicks through', () => {
  const onClick = vi.fn();
  render(<Button onClick={onClick}>Save</Button>);
  const btn = screen.getByRole('button', { name: 'Save' });
  expect(btn.getAttribute('type')).toBe('button');
  fireEvent.click(btn);
  expect(onClick).toHaveBeenCalledOnce();
});

it('Button keeps the primary look the app already uses', () => {
  render(<Button>Go</Button>);
  const cls = screen.getByRole('button').className;
  expect(cls).toContain('bg-accent');
  expect(cls).toContain('text-white');
});

it('Card with a title is a labelled region', () => {
  render(<Card title="Roster">rows</Card>);
  const region = screen.getByRole('region', { name: 'Roster' });
  expect(region.textContent).toContain('rows');
  expect(region.className).toContain('bg-panel');
});

it('Card without a title is a plain panel', () => {
  render(<Card data-testid="c">x</Card>);
  expect(screen.queryByRole('region')).toBeNull();
  expect(screen.getByTestId('c').className).toContain('border-line');
});

it('Card defaults to an h2 display heading and supports nested heading levels', () => {
  render(
    <>
      <Card title="Top panel">one</Card>
      <Card title="Nested panel" headingLevel="h3" headingVariant="panel">two</Card>
    </>,
  );
  const top = screen.getByRole('heading', { level: 2, name: 'Top panel' });
  expect(top.className).toContain('heading-display');
  const nested = screen.getByRole('heading', { level: 3, name: 'Nested panel' });
  expect(nested.className).toContain('font-sans');
  expect(nested.className).not.toContain('heading-display');
});

it('SectionHeading decouples semantic level from visual variant', () => {
  render(
    <>
      <SectionHeading>Default panel</SectionHeading>
      <SectionHeading as="h2" variant="display">Poster title</SectionHeading>
      <SectionHeading as="h3" variant="subtle">Muted subheading</SectionHeading>
      <SectionHeading as="h4" variant="display">Small semantic display</SectionHeading>
    </>,
  );
  const def = screen.getByRole('heading', { level: 2, name: 'Default panel' });
  expect(def.className).toContain('font-sans');
  expect(def.className).not.toContain('heading-display');

  const poster = screen.getByRole('heading', { level: 2, name: 'Poster title' });
  expect(poster.className).toContain('heading-display');

  const subtle = screen.getByRole('heading', { level: 3, name: 'Muted subheading' });
  expect(subtle.className).toContain('uppercase');
  expect(subtle.className).toContain('tracking-wide');
  expect(subtle.className).not.toContain('heading-display');

  const h4Display = screen.getByRole('heading', { level: 4, name: 'Small semantic display' });
  expect(h4Display.className).toContain('heading-display');
});

function TabsHarness() {
  const [active, setActive] = useState<'a' | 'b' | 'c'>('a');
  const tabs = [{ key: 'a' as const, label: 'Alpha' }, { key: 'b' as const, label: 'Beta', count: 2 }, { key: 'c' as const, label: 'Gamma' }];
  return (
    <>
      <Tabs tabs={tabs} active={active} onChange={setActive} label="Sections" />
      <div {...tabPanelProps(active)}>panel {active}</div>
    </>
  );
}

it('Tabs follow the ARIA tabs pattern', () => {
  render(<TabsHarness />);
  expect(screen.getByRole('tablist', { name: 'Sections' })).toBeTruthy();
  const alpha = screen.getByRole('tab', { name: 'Alpha' });
  expect(alpha.getAttribute('aria-selected')).toBe('true');
  expect(alpha.tabIndex).toBe(0);
  expect(screen.getByRole('tab', { name: 'Beta 2' }).tabIndex).toBe(-1);
  expect(screen.getByRole('tabpanel', { name: 'Alpha' }).textContent).toBe('panel a');
});

it('Tabs move with arrow keys, Home and End', () => {
  render(<TabsHarness />);
  const list = screen.getByRole('tablist');
  fireEvent.keyDown(list, { key: 'ArrowRight' });
  expect(screen.getByRole('tab', { name: 'Beta 2' }).getAttribute('aria-selected')).toBe('true');
  expect(document.activeElement).toBe(screen.getByRole('tab', { name: 'Beta 2' }));
  fireEvent.keyDown(list, { key: 'End' });
  expect(screen.getByRole('tab', { name: 'Gamma' }).getAttribute('aria-selected')).toBe('true');
  fireEvent.keyDown(list, { key: 'ArrowRight' });
  expect(screen.getByRole('tab', { name: 'Alpha' }).getAttribute('aria-selected')).toBe('true');
  fireEvent.keyDown(list, { key: 'ArrowLeft' });
  expect(screen.getByRole('tab', { name: 'Gamma' }).getAttribute('aria-selected')).toBe('true');
  fireEvent.keyDown(list, { key: 'Home' });
  expect(screen.getByRole('tab', { name: 'Alpha' }).getAttribute('aria-selected')).toBe('true');
});

it('Field ties its label, hint and error to the control', () => {
  render(
    <Field label="World name" hint="Shown to invited players" error="Required">
      <input />
    </Field>,
  );
  const input = screen.getByLabelText('World name');
  expect(input.tagName).toBe('INPUT');
  const described = input.getAttribute('aria-describedby') ?? '';
  expect(described.split(' ')).toHaveLength(2);
  expect(screen.getByRole('alert').textContent).toBe('Required');
});

it('Field keeps an id the control already has', () => {
  render(<Field label="Finish"><select id="finish"><option>Pin</option></select></Field>);
  expect(screen.getByLabelText('Finish').id).toBe('finish');
});

it('badges keep their colours', () => {
  render(<><AlignmentBadge alignment="heel" /><RoleBadge role="leader" /><RoleBadge role="unknown" /></>);
  expect(screen.getByText('heel').className).toContain('text-red-300');
  expect(screen.getByText('leader').className).toContain('text-amber-300');
  expect(screen.getByText('unknown').className).toContain('bg-gray-800');
});

it('HeatBar exposes its value as a meter', () => {
  render(<HeatBar value={72} />);
  const meter = screen.getByRole('meter', { name: 'Heat 72' });
  expect(meter.getAttribute('aria-valuenow')).toBe('72');
});

it('EmptyState and Skeleton render their text', () => {
  render(
    <>
      <EmptyState title="No shows yet" action={<Button>Book one</Button>}>Book a show to start.</EmptyState>
      <Skeleton label="Loading roster" />
    </>,
  );
  expect(screen.getByText('No shows yet')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Book one' })).toBeTruthy();
  expect(screen.getByRole('status').textContent).toContain('Loading roster');
});

it('CheckboxList picks several items by tapping, with no keyboard modifier', () => {
  function Harness() {
    const [picked, setPicked] = useState<string[]>([]);
    return (
      <CheckboxList
        legend="Wrestlers"
        options={[{ value: 'a', label: 'Ace' }, { value: 'b', label: 'Blaze' }, { value: 'c', label: 'Cole' }]}
        value={picked}
        onChange={setPicked}
        hint="Pick two or more."
      />
    );
  }
  render(<Harness />);
  const group = screen.getByRole('group', { name: 'Wrestlers' });
  expect(group.getAttribute('aria-describedby')).toBeTruthy();
  fireEvent.click(screen.getByRole('checkbox', { name: 'Ace' }));
  fireEvent.click(screen.getByRole('checkbox', { name: 'Cole' }));
  expect(screen.getByText('2 picked')).toBeTruthy();
  fireEvent.click(screen.getByRole('checkbox', { name: 'Ace' }));
  expect((screen.getByRole('checkbox', { name: 'Ace' }) as HTMLInputElement).checked).toBe(false);
  expect((screen.getByRole('checkbox', { name: 'Cole' }) as HTMLInputElement).checked).toBe(true);
});

it('CheckboxList says so when there is nothing to pick', () => {
  render(<CheckboxList legend="Members" options={[]} value={[]} onChange={() => {}} emptyText="No other wrestlers yet." />);
  expect(screen.getByText('No other wrestlers yet.')).toBeTruthy();
});

it('ConfirmButton asks first, focuses Cancel, and goes ahead only on the second press', () => {
  const onConfirm = vi.fn();
  render(<ConfirmButton label="Delete" question="Delete the save? This can't be undone." onConfirm={onConfirm} />);
  fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
  expect(onConfirm).not.toHaveBeenCalled();
  expect(screen.getByText("Delete the save? This can't be undone.")).toBeTruthy();
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Cancel' }));

  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull();
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Delete' }));

  fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
  fireEvent.keyDown(screen.getByRole('group', { name: 'Confirm' }), { key: 'Escape' });
  expect(screen.queryByRole('group', { name: 'Confirm' })).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
  fireEvent.click(screen.getAllByRole('button', { name: 'Delete' })[0]);
  expect(onConfirm).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole('group', { name: 'Confirm' })).toBeNull();
});
