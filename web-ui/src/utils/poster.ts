/** Fight poster colours: cream panels on black, rust red. Fixed so a saved poster looks the same anywhere. */
export const POSTER_COLORS = { ink: '#111010', cream: '#f2e8d0', rust: '#b5452a', muted: '#7a6f5f' } as const;
export const POSTER_SIZE = { width: 600, height: 850 } as const;

/** A drawing as a PNG file, through a canvas at twice its size. */
export async function posterPng(svg: SVGSVGElement): Promise<Blob> {
  const xml = new XMLSerializer().serializeToString(svg);
  const [, , width, height] = (svg.getAttribute('viewBox') ?? `0 0 ${POSTER_SIZE.width} ${POSTER_SIZE.height}`).split(' ').map(Number);
  const url = URL.createObjectURL(new Blob([xml], { type: 'image/svg+xml;charset=utf-8' }));
  try {
    const img = new Image();
    await new Promise<void>((resolve, reject) => {
      img.onload = () => resolve();
      img.onerror = () => reject(new Error('Could not draw the poster'));
      img.src = url;
    });
    const canvas = document.createElement('canvas');
    canvas.width = width * 2;
    canvas.height = height * 2;
    const ctx = canvas.getContext('2d');
    if (!ctx) throw new Error('Could not draw the poster');
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
    return await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob(b => (b ? resolve(b) : reject(new Error('Could not draw the poster'))), 'image/png'));
  } finally {
    URL.revokeObjectURL(url);
  }
}

/** Save a drawing as a picture on this device. */
export async function savePicture(svg: SVGSVGElement, filename: string): Promise<void> {
  const blob = await posterPng(svg);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}
