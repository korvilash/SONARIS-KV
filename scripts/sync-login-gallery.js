'use strict';

const fs = require('node:fs');
const path = require('node:path');

const galleryDirectory = path.resolve(__dirname, '../assets/login-gallery');
const manifestPath = path.join(galleryDirectory, 'manifest.json');
const imageNames = fs.readdirSync(galleryDirectory, { withFileTypes: true })
  .filter((entry) => entry.isFile() && /\.(jpe?g|png|webp)$/i.test(entry.name))
  .map((entry) => entry.name)
  .sort((a, b) => a.localeCompare(b));

fs.writeFileSync(manifestPath, JSON.stringify({ images: imageNames }, null, 2) + '\n');
console.log(`Galería actualizada: ${imageNames.length} imágenes.`);
