import type { HTMLAttributes, ReactNode, TableHTMLAttributes, TdHTMLAttributes, ThHTMLAttributes } from 'react';
import { cx } from './cx';

const ALIGN = { left: 'text-left', center: 'text-center', right: 'text-right' } as const;
export type TableAlign = keyof typeof ALIGN;

type TableCaption = Exclude<ReactNode, null | undefined | boolean>;

type AccessibleTableName =
  | { caption: TableCaption; captionHidden?: boolean; 'aria-label'?: string; 'aria-labelledby'?: string }
  | { 'aria-label': string; caption?: TableCaption; captionHidden?: boolean; 'aria-labelledby'?: string }
  | { 'aria-labelledby': string; caption?: TableCaption; captionHidden?: boolean; 'aria-label'?: string };

export type DataTableProps =
  Omit<TableHTMLAttributes<HTMLTableElement>, 'aria-label' | 'aria-labelledby'>
  & AccessibleTableName
  & { captionClassName?: string };

const hasTextAlign = (className?: string) => !!className && /\btext-(left|center|right)\b/.test(className);
const hasFontWeight = (className?: string) =>
  !!className && /\bfont-(thin|extralight|light|normal|medium|semibold|bold|extrabold|black)\b/.test(className);

/**
 * Semantic HTML data table that requires an accessible name at compile time
 * via `caption`, `aria-label`, or `aria-labelledby`.
 */
export function DataTable({
  caption,
  captionHidden = false,
  captionClassName,
  className,
  children,
  ...rest
}: DataTableProps) {
  return (
    <table className={cx('w-full', className)} {...rest}>
      {caption !== undefined && (
        <caption className={cx(captionHidden && 'sr-only', captionClassName)}>{caption}</caption>
      )}
      {children}
    </table>
  );
}

export type TableHeadProps = HTMLAttributes<HTMLTableSectionElement>;

export function TableHead({ className, ...rest }: TableHeadProps) {
  return <thead className={className} {...rest} />;
}

export type TableBodyProps = HTMLAttributes<HTMLTableSectionElement>;

export function TableBody({ className, ...rest }: TableBodyProps) {
  return <tbody className={className} {...rest} />;
}

export interface ColHeaderProps extends Omit<ThHTMLAttributes<HTMLTableCellElement>, 'scope'> {
  scope?: 'col' | 'colgroup';
  align?: TableAlign;
}

/** Column header cell (`<th scope="col">`) defaulting to left alignment. */
export function ColHeader({ scope = 'col', align, className, ...rest }: ColHeaderProps) {
  const alignClass = align ? ALIGN[align] : hasTextAlign(className) ? '' : 'text-left';
  return <th scope={scope} className={cx(alignClass, className)} {...rest} />;
}

export interface RowHeaderProps extends Omit<ThHTMLAttributes<HTMLTableCellElement>, 'scope'> {
  scope?: 'row' | 'rowgroup';
  align?: TableAlign;
}

/** Row header cell (`<th scope="row">`) defaulting to `text-left font-normal` to match data cell typography. */
export function RowHeader({ scope = 'row', align, className, ...rest }: RowHeaderProps) {
  const alignClass = align ? ALIGN[align] : hasTextAlign(className) ? '' : 'text-left';
  const weightClass = hasFontWeight(className) ? '' : 'font-normal';
  return <th scope={scope} className={cx(alignClass, weightClass, className)} {...rest} />;
}

export interface TableCellProps extends TdHTMLAttributes<HTMLTableCellElement> {
  align?: TableAlign;
}

export function TableCell({ align, className, ...rest }: TableCellProps) {
  return <td className={cx(align && ALIGN[align], className)} {...rest} />;
}
