/**
 * @file scripts/check-syntax.js
 * @brief 使用 node --check 扫描后端 JS 文件，作为无依赖代码质量门禁。
 */
const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const root = path.join(__dirname, '..');
const ignoredDirs = new Set(['node_modules', 'uploads', 'data']);

const walk = (dir, files = []) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        if (entry.isDirectory()) {
            if (!ignoredDirs.has(entry.name)) walk(path.join(dir, entry.name), files);
        } else if (entry.isFile() && entry.name.endsWith('.js')) {
            files.push(path.join(dir, entry.name));
        }
    }
    return files;
};

const files = walk(root);
let failed = 0;
for (const file of files) {
    const result = spawnSync(process.execPath, ['--check', file], { stdio: 'pipe', encoding: 'utf8' });
    if (result.status !== 0) {
        failed += 1;
        console.error(`\n[syntax] ${path.relative(root, file)} failed`);
        console.error(result.stderr || result.stdout);
    }
}

if (failed > 0) {
    console.error(`[syntax] ${failed}/${files.length} files failed.`);
    process.exit(1);
}

console.log(`[syntax] ${files.length} backend JS files passed.`);
