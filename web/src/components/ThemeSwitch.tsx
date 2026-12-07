// The theme control: follow the device, or force light or dark.
import { useEffect, useState } from "react";

import { applyTheme, followDevice, savedTheme, type ThemeChoice } from "../theme";

const CHOICES: { id: ThemeChoice; label: string }[] = [
  { id: "system", label: "System" },
  { id: "light", label: "Light" },
  { id: "dark", label: "Dark" },
];

export default function ThemeSwitch() {
  const [choice, setChoice] = useState<ThemeChoice>(savedTheme);

  useEffect(() => followDevice(choice), [choice]);

  return (
    <div className="segmented segmented--small" role="group" aria-label="Theme">
      {CHOICES.map((item) => (
        <button
          key={item.id}
          type="button"
          aria-pressed={choice === item.id}
          onClick={() => {
            setChoice(item.id);
            applyTheme(item.id, true);
          }}
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}
