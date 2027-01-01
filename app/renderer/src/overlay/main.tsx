import "@fontsource/ibm-plex-sans-arabic/500.css";
import "@fontsource/ibm-plex-sans-arabic/700.css";
import "./overlay.css";
import { type ComponentType, useEffect, useReducer } from "react";
import { createRoot } from "react-dom/client";
import type { Block, BlockResult, Label, Language, LiveSettings, OverlayBridge, OverlayMessage, Rect } from "../../../shared";
import { LanguageContext } from "../strings";
import { LiveScreen } from "./LiveScreen";
import { RegionScreen } from "./RegionScreen";
import { SnapshotScreen } from "./SnapshotScreen";

declare global {
  interface Window {
    overlay: OverlayBridge;
  }
}

export interface ScreenState {
  language: Language;
  look: LiveSettings | null;
  line: { text: string; box: Rect; error: string | null } | null;
  labels: Label[];
  /** Why the newest texts of full screen mode have no translation. */
  labelError: string | null;
  busy: boolean;
  region: { image: string; region: Rect } | null;
  blocks: Block[] | null;
  results: BlockResult[] | null;
  failed: string | null;
}

const EMPTY: ScreenState = {
  language: "ar", look: null, line: null, labels: [], labelError: null, busy: false, region: null, blocks: null, results: null, failed: null,
};

function reduce(state: ScreenState, message: OverlayMessage): ScreenState {
  switch (message.type) {
    case "look": return { ...state, look: message.look, language: message.language };
    case "line": return { ...state, line: message };
    case "labels": return { ...state, labels: message.labels, labelError: message.error };
    case "clear": return { ...state, line: null };
    case "busy": return { ...state, busy: message.on };
    case "region": return { ...state, region: message };
    case "blocks": return { ...state, blocks: message.blocks };
    case "results": return { ...state, results: message.results };
    case "failed": return { ...state, failed: message.code };
  }
}

const SCREENS: Record<string, ComponentType<ScreenState>> = {
  live: LiveScreen,
  region: RegionScreen,
  snapshot: SnapshotScreen,
};

function Overlay() {
  const [state, dispatch] = useReducer(reduce, EMPTY);
  useEffect(() => {
    window.overlay.onMessage(dispatch);
    window.overlay.ready();
  }, []);
  const Screen = SCREENS[location.hash.slice(1)];
  return (
    <LanguageContext value={state.language}>
      {state.look && <Screen {...state} />}
    </LanguageContext>
  );
}

createRoot(document.getElementById("root")!).render(<Overlay />);
