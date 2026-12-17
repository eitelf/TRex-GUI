/** A small "i" mark that shows details on mouse-over and on keyboard focus (#52).
 *  A click does nothing, so the mark can sit inside a <label> without toggling its input. */
export function InfoTip({ text, testId }: { text: string; testId?: string }) {
  return (
    <span
      className="info-tip"
      tabIndex={0}
      role="note"
      aria-label={text}
      data-tip={text}
      data-testid={testId}
      onClick={(e) => e.preventDefault()}
    >
      ⓘ
    </span>
  );
}
