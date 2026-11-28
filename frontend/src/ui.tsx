import { createContext, useContext } from "react";
import type { CalendarEvent, Call, Email, Reminder, Task } from "./types";

export type ModalState =
  | { kind: "reminder"; item?: Reminder }
  | { kind: "call" }
  | { kind: "voice" }
  | { kind: "call-detail"; item: Call }
  | { kind: "email"; item: Email }
  | { kind: "compose" }
  | { kind: "task"; item?: Task; listId?: string }
  | { kind: "event"; item?: CalendarEvent; date?: string }
  | null;
export const UIContext = createContext<{
  open: (modal: ModalState) => void;
  notify: (message: string) => void;
}>({ open: () => {}, notify: () => {} });
export const useUI = () => useContext(UIContext);
