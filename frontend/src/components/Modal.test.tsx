import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Modal } from "@/components/Modal";

/** Same shape as the Guard's walk-in form: the input's state lives in the
 * component that renders <Modal>, and onClose is a new function on every
 * render. */
function FormInModal({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState("");
  return (
    <Modal open onClose={() => { setName(""); onClose(); }} title="Walk-in visitor">
      <label htmlFor="visitor-name">Visitor's name</label>
      <input id="visitor-name" value={name} onChange={(e) => setName(e.target.value)} />
    </Modal>
  );
}

describe("Modal", () => {
  it("keeps the cursor in the input while typing (user-reported: one letter, then focus jumped away)", async () => {
    const user = userEvent.setup();
    render(<FormInModal onClose={() => {}} />);
    const input = screen.getByLabelText("Visitor's name");

    await user.click(input);
    await user.keyboard("RAMESH");

    expect(input).toHaveValue("RAMESH");
    expect(input).toHaveFocus();
  });

  it("moves focus into the dialog when it opens", () => {
    render(<FormInModal onClose={() => {}} />);
    expect(screen.getByRole("dialog")).toHaveFocus();
  });

  it("closes on Escape with the latest onClose", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<FormInModal onClose={onClose} />);
    await user.type(screen.getByLabelText("Visitor's name"), "A");
    await user.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
