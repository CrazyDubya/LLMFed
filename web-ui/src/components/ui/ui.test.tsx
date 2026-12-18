// @vitest-environment jsdom
import { useRef, useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { AlignmentBadge, Button, Card, CheckboxList, ConfirmButton, Dialog, EmptyState, Field, HeatBar, RoleBadge, Skeleton, Tabs, tabPanelProps, useDialogFocus } from '.';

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

it('Dialog traps Tab/Shift+Tab in modal mode, handles dynamic controls, and restores focus on Escape', () => {
  function ModalHarness() {
    const [open, setOpen] = useState(false);
    const [extra, setExtra] = useState(false);
    const openerRef = useRef<HTMLButtonElement>(null);
    const headingRef = useRef<HTMLHeadingElement>(null);

    return (
      <div>
        <button ref={openerRef} type="button" onClick={() => setOpen(true)}>Open modal</button>
        <Dialog
          open={open}
          onClose={() => setOpen(false)}
          modal
          initialFocusRef={headingRef}
          returnFocusRef={openerRef}
          aria-labelledby="modal-title"
        >
          <h2 id="modal-title" ref={headingRef} tabIndex={-1}>Modal title</h2>
          <button type="button" onClick={() => setOpen(false)}>Close</button>
          <button type="button" onClick={() => setExtra(true)}>Add action</button>
          {extra && <button type="button">Dynamic action</button>}
        </Dialog>
      </div>
    );
  }

  render(<ModalHarness />);
  const opener = screen.getByRole('button', { name: 'Open modal' });
  opener.focus();
  fireEvent.click(opener);

  const dialog = screen.getByRole('dialog', { name: 'Modal title' });
  expect(dialog.getAttribute('aria-modal')).toBe('true');
  expect(document.activeElement).toBe(screen.getByText('Modal title'));

  const closeBtn = screen.getByRole('button', { name: 'Close' });
  const addBtn = screen.getByRole('button', { name: 'Add action' });

  // Shift+Tab from heading (before first tabbable) wraps to last tabbable
  fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
  expect(document.activeElement).toBe(addBtn);

  // Tab from last tabbable wraps to first tabbable
  fireEvent.keyDown(window, { key: 'Tab' });
  expect(document.activeElement).toBe(closeBtn);

  // Shift+Tab from first tabbable wraps to last tabbable
  fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
  expect(document.activeElement).toBe(addBtn);

  // Dynamically added control becomes the new last tabbable element
  fireEvent.click(addBtn);
  const dynamicBtn = screen.getByRole('button', { name: 'Dynamic action' });
  closeBtn.focus();
  fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
  expect(document.activeElement).toBe(dynamicBtn);
  fireEvent.keyDown(window, { key: 'Tab' });
  expect(document.activeElement).toBe(closeBtn);

  // Escape closes and restores focus to opener
  fireEvent.keyDown(window, { key: 'Escape' });
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.activeElement).toBe(opener);
});

it('useDialogFocus supports non-modal popovers with Escape focus return and non-stealing outside clicks', () => {
  function PopoverHarness() {
    const [open, setOpen] = useState(false);
    const wrapperRef = useRef<HTMLDivElement>(null);
    const triggerRef = useRef<HTMLButtonElement>(null);
    const { dialogRef, dialogProps, suppressNextFocusRestore } = useDialogFocus({
      open,
      onClose: () => setOpen(false),
      modal: false,
      returnFocusRef: triggerRef,
      closeOnOutsideClick: true,
      outsideClickContainerRef: wrapperRef,
    });

    return (
      <div>
        <div ref={wrapperRef}>
          <button ref={triggerRef} type="button" onClick={() => setOpen(v => !v)}>Toggle</button>
          {open && (
            <div ref={dialogRef} {...dialogProps} aria-label="Menu">
              <button type="button">First item</button>
              <button type="button" onClick={() => { suppressNextFocusRestore(); setOpen(false); }}>Navigate away</button>
            </div>
          )}
        </div>
        <button type="button">Outside target</button>
      </div>
    );
  }

  render(<PopoverHarness />);
  const trigger = screen.getByRole('button', { name: 'Toggle' });
  const outside = screen.getByRole('button', { name: 'Outside target' });

  // Open moves focus to first tabbable descendant; non-modal omits aria-modal
  fireEvent.click(trigger);
  const dialog = screen.getByRole('dialog', { name: 'Menu' });
  expect(dialog.hasAttribute('aria-modal')).toBe(false);
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'First item' }));

  // Escape closes and restores focus to trigger
  fireEvent.keyDown(window, { key: 'Escape' });
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.activeElement).toBe(trigger);

  // Outside click closes without stealing focus back to trigger
  fireEvent.click(trigger);
  expect(screen.getByRole('dialog', { name: 'Menu' })).toBeTruthy();
  outside.focus();
  fireEvent.mouseDown(outside);
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.activeElement).toBe(outside);

  // suppressNextFocusRestore prevents moving focus back to trigger
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole('button', { name: 'Navigate away' }));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.activeElement).not.toBe(trigger);
});
