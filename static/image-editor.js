"use strict";

const instagramImageRatio = (width, height) =>
  width / height >= 0.8 && width / height <= 1.91;

class ComposeImageEditor {
  constructor({ onChange, onError }) {
    this.onChange = onChange;
    this.onError = onError;
    this.panel = document.getElementById("image-editor");
    this.canvas = this.control("canvas");
    this.revision = 0;
    this.source = null;
    this.file = null;
    this.applied = null;
    this.loading = null;

    this.control("close").onclick = () => this.panel.close();
    this.control("reset").onclick = () => {
      this.resetControls();
      this.draw();
    };
    this.control("rotate").onclick = () => {
      this.rotation = (this.rotation + 1) % 4;
      this.draw();
    };
    this.control("flip").onclick = () => {
      this.flipped = !this.flipped;
      this.draw();
    };
    this.panel.addEventListener("input", () => this.draw());
    this.control("apply").onclick = () => this.withImage(() => this.apply());
    this.control("download").onclick = () =>
      this.withImage(async () => {
        const file = await this.exportFile();
        if (!file) return;
        const link = document.createElement("a");
        link.href = URL.createObjectURL(file);
        link.download = "cruxhub-image.jpg";
        document.body.append(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      });
    this.dragImage();
  }

  control(name) {
    return document.getElementById(`editor-${name}`);
  }

  setSource(source) {
    if (source === this.source) return;
    this.revision += 1;
    this.panel.close();
    this.source = source;
    this.image = null;
    this.applied = null;
    this.appliedSettings = null;
    if (this.url) URL.revokeObjectURL(this.url);
    this.url = null;
    this.file = null;
    const revision = this.revision;
    this.loading = source
      ? this.load(source, revision).catch(() => {
          if (revision === this.revision) {
            this.onError("Cannot open that image. Choose a valid JPG or PNG.");
          }
        })
      : null;
  }

  async load(source, revision) {
    const file =
      source instanceof Blob
        ? source
        : await this.loadSavedImage(source);
    if (file.size > 100_000_000) throw Error("File too large");
    if (revision !== this.revision) return;
    this.url = URL.createObjectURL(file);
    const image = new Image();
    image.src = this.url;
    await image.decode();
    if (revision !== this.revision) return;
    this.image = image;
    this.file = file;
    this.onChange();
  }

  async loadSavedImage(url) {
    const response = await fetch(url);
    if (!response.ok) throw Error("Image unavailable");
    return response.blob();
  }

  async withImage(action) {
    const revision = this.revision;
    await this.loading;
    if (revision !== this.revision) return;
    if (!this.image) return this.onError("Attach a JPG or PNG first.");
    try {
      await action();
    } catch (error) {
      this.onError(error.message || "Image export failed.");
    }
  }

  resetControls() {
    this.rotation = 0;
    this.flipped = false;
    this.control("preset").value =
      this.image.naturalHeight > this.image.naturalWidth ? "1080x1350" : "1080x1080";
    const values = {
      width: 1080,
      height: 1080,
      mode: "fit",
      color: "#ffffff",
      zoom: 100,
      x: 0,
      y: 0,
      brightness: 100,
    };
    for (const [key, value] of Object.entries(values)) this.control(key).value = value;
  }

  open() {
    return this.withImage(() => {
      if (this.appliedSettings) this.restoreSettings(this.appliedSettings);
      else this.resetControls();
      this.draw();
      this.panel.showModal();
    });
  }

  quickFit() {
    return this.withImage(async () => {
      this.resetControls();
      await this.apply();
    });
  }

  restoreOriginal() {
    this.applied = null;
    this.appliedSettings = null;
    this.onChange();
  }

  dimensions() {
    const image = this.image;
    if (!image) return null;
    return this.applied?.dimensions || [image.naturalWidth, image.naturalHeight];
  }

  readSettings() {
    const value = (key) => this.control(key).value;
    const preset = value("preset");
    const [width, height] = (preset === "custom"
      ? [value("width"), value("height")]
      : preset.split("x")
    ).map(Number);
    return {
      preset, width, height, mode: value("mode"), color: value("color"),
      zoom: +value("zoom"), x: +value("x"), y: +value("y"),
      brightness: +value("brightness"), rotation: this.rotation, flipped: this.flipped,
    };
  }

  restoreSettings(settings) {
    for (const [key, value] of Object.entries(settings)) {
      if (key === "rotation" || key === "flipped") this[key] = value;
      else this.control(key).value = value;
    }
  }

  draw() {
    const settings = this.readSettings();
    const { width, height, rotation, mode, color, zoom, x, y, brightness, flipped } =
      settings;
    this.control("custom").hidden = settings.preset !== "custom";
    const valid =
      Number.isInteger(width) && width >= 320 && width <= 1920 &&
      Number.isInteger(height) && height >= 168 && height <= 1920;
    this.control("apply").disabled = !valid;
    this.control("download").disabled = !valid;
    if (!valid) {
      this.control("status").textContent =
        "Use a width of 320–1920 px and height of 168–1920 px.";
      return null;
    }
    this.control("size").textContent = `${width} × ${height} px · JPG`;
    this.control("status").textContent = !document.querySelector("#dest input:checked ~ .instagram") ? "Ready to apply your crop." : instagramImageRatio(width, height)
      ? "Aspect ratio fits Instagram feed photos."
      : "Outside Instagram’s range. Choose Square, Portrait or Landscape for Instagram.";
    this.canvas.width = width;
    this.canvas.height = height;
    const ctx = this.canvas.getContext("2d", { alpha: false });
    const { naturalWidth, naturalHeight } = this.image;
    const rotatedWidth = rotation % 2 ? naturalHeight : naturalWidth;
    const rotatedHeight = rotation % 2 ? naturalWidth : naturalHeight;
    const scale = (mode === "crop" ? Math.max : Math.min)(
      width / rotatedWidth,
      height / rotatedHeight,
    ) * zoom / 100;
    const travelX = Math.abs(width - rotatedWidth * scale) / 2;
    const travelY = Math.abs(height - rotatedHeight * scale) / 2;

    ctx.fillStyle = color;
    ctx.fillRect(0, 0, width, height);
    ctx.imageSmoothingQuality = "high";
    ctx.translate(width / 2 + x * travelX / 100, height / 2 + y * travelY / 100);
    ctx.rotate(rotation * Math.PI / 2);
    ctx.scale(flipped ? -1 : 1, 1);
    ctx.filter = `brightness(${brightness}%)`;
    const renderedWidth = naturalWidth * scale;
    const renderedHeight = naturalHeight * scale;
    ctx.drawImage(
      this.image,
      -renderedWidth / 2, -renderedHeight / 2,
      renderedWidth, renderedHeight,
    );
    return settings;
  }

  async exportFile() {
    const settings = this.draw();
    if (!settings) return null;
    const revision = this.revision;
    const blob = await new Promise((resolve) => this.canvas.toBlob(resolve, "image/jpeg", 0.92));
    if (revision !== this.revision) return null;
    if (!blob) throw Error("Cannot export this image.");
    return new File([blob], "cruxhub-image.jpg", { type: "image/jpeg" });
  }

  async apply() {
    const settings = this.readSettings();
    const file = await this.exportFile();
    if (!file) return;
    this.applied = { file, dimensions: [settings.width, settings.height] };
    this.appliedSettings = settings;
    this.panel.close();
    this.onChange();
  }

  dragImage() {
    let drag = null;
    this.canvas.onpointerdown = (event) => {
      if (event.button !== 0) return;
      this.canvas.setPointerCapture(event.pointerId);
      drag = {
        x: event.clientX,
        y: event.clientY,
        offsetX: +this.control("x").value,
        offsetY: +this.control("y").value,
        pointer: event.pointerId,
      };
    };
    this.canvas.onpointermove = (event) => {
      if (!drag || drag.pointer !== event.pointerId) return;
      const bounds = this.canvas.getBoundingClientRect();
      const clamp = (n) => Math.max(-100, Math.min(100, Math.round(n)));
      this.control("x").value = clamp(
        drag.offsetX + (event.clientX - drag.x) / bounds.width * 200,
      );
      this.control("y").value = clamp(
        drag.offsetY + (event.clientY - drag.y) / bounds.height * 200,
      );
      this.draw();
    };
    this.canvas.onlostpointercapture = () => { drag = null; };
  }
}
