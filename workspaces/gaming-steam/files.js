// Files that the renter sends from the space to their own computer. Nothing leaves without their click in the space.
import { PacketReader } from './packets.js';

const KEEP = 16 * 1024 * 1024; // the browser may put finished parts on its disk

// answer: sends text to the space. save: gives the browser a name and a Blob. tell: shows a short text, for some seconds.
// most: the largest size accepted now, in bytes (the free site carries little).
export class Receiver {
  constructor({ answer, save, tell, most = () => Infinity }) {
    Object.assign(this, { answer, save, tell, most });
    this.reader = new PacketReader(packet => this.take(String.fromCharCode(packet[0]), packet.subarray(1)), 4);
    this.file = null;
  }

  push(bytes) { this.reader.push(bytes); }

  take(kind, data) {
    if (kind === 'f') {
      const { name, size } = JSON.parse(new TextDecoder().decode(data));
      if (size > this.most()) {
        this.file = null; this.answer('s\n');
        this.tell(`« ${name} » est trop gros pour passer par le site : il faut la liaison directe.`, 10);
        return;
      }
      this.file = { name, size, got: 0, shown: -1, parts: [], held: [], weight: 0 };
      this.tell(`Téléchargement de « ${name} »…`);
    } else if (!this.file) return;
    else if (kind === 'd') {
      const file = this.file;
      file.held.push(data); file.weight += data.length; file.got += data.length;
      if (file.weight >= KEEP) this.fold(file);
      this.answer(`a ${file.got}\n`);
      const percent = Math.floor(file.got * 100 / file.size);
      if (percent !== file.shown) { file.shown = percent; this.tell(`Téléchargement de « ${file.name} » : ${percent} %`); }
    } else if (kind === 'e') {
      const file = this.file; this.file = null; this.fold(file);
      this.save(file.name, new Blob(file.parts));
      this.tell(''); // what the page shows next has the button that always works
    } else this.cut();
  }

  fold(file) { file.parts.push(new Blob(file.held)); file.held = []; file.weight = 0; }

  cut() { if (this.file) { this.tell(`« ${this.file.name} » n'a pas pu être téléchargé. Cliquez à nouveau dessus.`, 10); this.file = null; } }
}

// Shows a file that has arrived. The browser may drop a file that no click on the page asked for, and never says so.
// Where it can, the renter chooses the folder, and the page knows that the file is there; elsewhere, a plain download.
export function offer(place, name, blob, after = () => {}) {
  const box = document.createElement('div'), text = document.createElement('p');
  const way = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: name, textContent: 'Enregistrer sur cet ordinateur' });
  const close = Object.assign(document.createElement('button'), { textContent: 'Fermer' });
  const tell = (said, next) => { text.textContent = said; way.textContent = next; after(); };
  const plain = () => tell(`« ${name} » : regardez dans le dossier « Téléchargements » de cet ordinateur (touches Ctrl et J).`, 'Enregistrer à nouveau');
  text.textContent = `« ${name} » est arrivé.`;
  let choose = Boolean(window.showSaveFilePicker), busy = false;
  way.onclick = async event => {
    if (!choose) { plain(); return; }
    event.preventDefault();
    if (busy) return;
    busy = true;
    let file;
    try {
      file = await window.showSaveFilePicker({ suggestedName: name });
      const disk = await file.createWritable();
      await disk.write(blob); await disk.close();
      tell(`« ${file.name} » est enregistré dans le dossier que vous avez choisi.`, 'Enregistrer à nouveau');
    } catch (error) {
      if (file) tell(`« ${name} » n'a pas pu être écrit. Vérifiez la place libre ou choisissez un autre dossier.`, 'Réessayer');
      else if (error.name === 'AbortError') tell(`« ${name} » n'est pas encore enregistré.`, 'Enregistrer sur cet ordinateur');
      else { choose = false; way.click(); } // this browser has the window but refuses it here
    } finally { busy = false; }
  };
  close.onclick = () => { box.remove(); URL.revokeObjectURL(way.href); after(); };
  box.append(text, way, close); place.append(box);
}
