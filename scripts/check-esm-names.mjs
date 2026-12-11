/**
 * ESM name-resolution gate for the web client.
 *
 * Full `checkJs` on app.js/media-client.js is a larger migration (hundreds of
 * DOM-typing errors), but the bug class that matters after the classic-script
 * → ESM migration is "identifier exists in the other module's old shared
 * scope but is no longer imported": that is exactly TS2304 (Cannot find name).
 *
 * This script type-checks the migrated modules and fails only on TS2304.
 * Usage: node scripts/check-esm-names.mjs
 */
import ts from 'typescript';

const rootNames = [
    'app/static/aethra-globals.d.ts',
    'app/static/app.js',
    'app/static/media-client.js',
];

const options = {
    allowJs: true,
    checkJs: true,
    noEmit: true,
    target: ts.ScriptTarget.ES2022,
    module: ts.ModuleKind.ESNext,
    moduleResolution: ts.ModuleResolutionKind.Bundler,
    skipLibCheck: true,
};

const program = ts.createProgram(rootNames, options);
const diagnostics = ts.getPreEmitDiagnostics(program).filter((d) => d.code === 2304);

if (diagnostics.length === 0) {
    console.log('ESM name check: OK (no unresolved identifiers)');
    process.exit(0);
}

for (const diagnostic of diagnostics) {
    const message = ts.flattenDiagnosticMessageText(diagnostic.messageText, '\n');
    if (diagnostic.file && diagnostic.start != null) {
        const { line, character } = diagnostic.file.getLineAndCharacterOfPosition(diagnostic.start);
        console.error(`${diagnostic.file.fileName}:${line + 1}:${character + 1} TS2304: ${message}`);
    } else {
        console.error(`TS2304: ${message}`);
    }
}
console.error(`\nESM name check failed: ${diagnostics.length} unresolved identifier(s).`);
process.exit(1);
