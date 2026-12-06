/**
 * Writes Party's launcher icons into android/app/src/main/res: `npm run icon`.
 * Adaptive (background + foreground, 108 dp), legacy square and round (48 dp). And the
 * Mac app's (macos/Party-macOS/Assets.xcassets): a rounded square on Apple's grid, 824
 * of 1024 with a clear margin, so it sits in the Dock like the other apps.
 */
import {mkdirSync, writeFileSync} from 'fs';
import {join} from 'path';

import {drawBackground, drawGrid, mask, Raster, roundRect} from './icon';

const RES = join(__dirname, '..', 'android', 'app', 'src', 'main', 'res');
const DENSITIES: [string, number][] = [
  ['mdpi', 1],
  ['hdpi', 1.5],
  ['xhdpi', 2],
  ['xxhdpi', 3],
  ['xxxhdpi', 4],
];

test('render the launcher icons', () => {
  for (const [name, k] of DENSITIES) {
    const dir = join(RES, `mipmap-${name}`);
    mkdirSync(dir, {recursive: true});
    const fg = Math.round(108 * k);
    const bg = new Raster(fg, fg);
    drawBackground(bg, fg);
    writeFileSync(join(dir, 'ic_launcher_background.png'), bg.png());
    const fore = new Raster(fg, fg);
    // A launcher may cut the 108 dp layer down to a 66 dp circle: the grid and its badge
    // fit inside that (Joe, 2026-12-03: the badge was cut off).
    drawGrid(fore, fg, 0.4);
    writeFileSync(join(dir, 'ic_launcher_foreground.png'), fore.png());
    const lg = Math.round(48 * k);
    const square = new Raster(lg, lg);
    drawBackground(square, lg);
    drawGrid(square, lg, 0.54);
    mask(square, roundRect(lg, lg * 0.18));
    writeFileSync(join(dir, 'ic_launcher.png'), square.png());
    const round = new Raster(lg, lg);
    drawBackground(round, lg);
    drawGrid(round, lg, 0.48);
    mask(round, roundRect(lg, lg / 2));
    writeFileSync(join(dir, 'ic_launcher_round.png'), round.png());
  }
  // The Mac's: draw the square at its own size, then set it in the transparent canvas.
  const MAC = join(__dirname, '..', 'macos', 'Party-macOS', 'Assets.xcassets', 'AppIcon.appiconset');
  for (const n of [16, 32, 64, 128, 256, 512, 1024]) {
    const c = Math.round((n * 824) / 1024);
    const sq = new Raster(c, c);
    drawBackground(sq, c);
    drawGrid(sq, c, 0.54);
    mask(sq, roundRect(c, c * 0.225));
    const out = new Raster(n, n);
    const off = Math.round((n - c) / 2);
    for (let y = 0; y < c; y++) out.data.set(sq.data.subarray(y * c * 4, (y + 1) * c * 4), ((y + off) * n + off) * 4);
    writeFileSync(join(MAC, `icon_${n}.png`), out.png());
  }
  // A big one for the README and the store.
  const big = new Raster(512, 512);
  drawBackground(big, 512);
  drawGrid(big, 512, 0.54);
  mask(big, roundRect(512, 92));
  writeFileSync(join(__dirname, '..', 'icon', 'party-512.png'), (mkdirSync(join(__dirname, '..', 'icon'), {recursive: true}), big.png()));
});
