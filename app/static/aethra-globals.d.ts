// Globals and pragmatic typing aids for the web client.
//
// Classic vendor scripts are loaded before the app module (index.html:
// lucide.min.js), so their globals are declared here for checkJs.

declare const lucide: {
    createIcons: (options?: unknown) => void;
    [key: string]: any;
};

// app.js / media-client.js are large untyped JS migrated from a shared
// classic-script scope. While they are being split and annotated, allow
// ad-hoc properties on DOM nodes and on window (timers, dataset-like state,
// cached objects). This keeps the type-check focused on real mistakes
// (unresolved names, wrong arguments, missing imports) instead of hundreds
// of "property does not exist" errors.
interface Element {
    [key: string]: any;
}

interface Window {
    webkitAudioContext: any;
    [key: string]: any;
}

interface Function {
    [key: string]: any;
}

// HTTP errors carry ad-hoc `.status` (and sometimes `.detail`) — attached via
// Object.assign in media-client/upload and read in catch blocks. Declared here
// so catch-variable property access type-checks without per-site casts.
interface Error {
    [key: string]: any;
}
