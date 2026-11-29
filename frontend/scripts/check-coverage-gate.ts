import fs from 'node:fs';
import path from 'node:path';
import { ROUTE_REGISTRY } from '../src/app/registry';
import { NAV_GROUPS } from '../src/components/shell/navigation';

const errors: string[] = [];

// 1. Check for duplicate paths in ROUTE_REGISTRY
const seen = new Set<string>();
for (const entry of ROUTE_REGISTRY) {
  if (seen.has(entry.path)) {
    errors.push(`Duplicate route path in registry: ${entry.path}`);
  }
  seen.add(entry.path);
}

// 2. Check static-before-dynamic precedence for /reports/* and /audits/*
function assertStaticBeforeDynamic(prefix: string) {
  let seenDynamic = false;
  for (const entry of ROUTE_REGISTRY) {
    if (!entry.path.startsWith(prefix)) continue;
    const remainder = entry.path.slice(prefix.length);
    const isDynamic = remainder.startsWith(':');
    if (isDynamic) {
      seenDynamic = true;
    } else if (seenDynamic && remainder.length > 0) {
      errors.push(`Static route ${entry.path} is registered after a dynamic ${prefix}:id route.`);
    }
  }
}
assertStaticBeforeDynamic('/reports/');
assertStaticBeforeDynamic('/audits/');

// 3. Check every non-public route maps to a valid NAV_GROUPS id
const validGroups = new Set([...NAV_GROUPS.map((g) => g.id), 'public']);
for (const entry of ROUTE_REGISTRY) {
  if (!validGroups.has(entry.group)) {
    errors.push(`Route ${entry.path} references unknown nav group "${entry.group}".`);
  }
}

// 4. Honesty gate: no production source file in src/ may import mock/demo fixtures
function walk(dir: string, acc: string[] = []): string[] {
  for (const item of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, item.name);
    if (item.isDirectory()) {
      if (item.name !== 'test' && item.name !== '__mocks__') walk(full, acc);
    } else if (/\.(ts|tsx)$/.test(item.name) && !item.name.endsWith('.test.ts') && !item.name.endsWith('.test.tsx')) {
      acc.push(full);
    }
  }
  return acc;
}

const srcDir = path.resolve(process.cwd(), 'src');
for (const file of walk(srcDir)) {
  const text = fs.readFileSync(file, 'utf8');
  if (/from\s+['"][^'"]*(?:mock|fixture|demoData)[^'"]*['"]/i.test(text)) {
    errors.push(`Production file imports mock/demo fixture: ${path.relative(process.cwd(), file)}`);
  }
}

if (errors.length > 0) {
  console.error('Coverage & Honesty Gate FAILED:');
  for (const err of errors) console.error(`  - ${err}`);
  process.exit(1);
}

console.log(`Coverage & Honesty Gate PASSED (${ROUTE_REGISTRY.length} canonical routes verified, 0 mock imports).`);
