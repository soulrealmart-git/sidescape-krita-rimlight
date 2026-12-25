# How to Auto Rim Light for 2D Artists (Krita)

A rim light is the thin bright edge that separates a character or a prop from its background. Painting it by hand on every sprite is slow, and it has to be redone each time the silhouette changes.

This guide uses **SideScape Rim Light Map**, a free Krita plugin that builds the rim from the shape you have already painted. You watch it update while you paint, then save it as a separate image.

![Painting a rock while the rim light preview follows in the docker](images/demo.gif)

![The docker with its preview settings open](images/preview.png)

## What you get

A **rim light map**: a black and white picture, the same size as your art. White receives rim light, black does not.

![The same bush as a rim light map](images/map.png)

Because it is a separate file, your painting is never changed. You can use the map as a layer in Krita or as a light mask in a game engine.

## 1. Install

Needs Krita 5.x. No other libraries.

1. In Krita choose **Tools → Scripts → Import Python Plugin from Web...**
2. Paste the address of this GitHub repository.
3. Enable the plugin when asked, then restart Krita.

The [README](README.md) has the ZIP and manual methods.

## 2. Prepare your art

The plugin finds the outline from transparency, so:

- Paint your subject on a transparent background. Hide or delete the white background layer.
- Or keep the background, select your subject's layer, and set **Source** to **Active Layer** (8-bit RGBA layers).
- Save the file once (`Ctrl+S`). The map is saved in the same folder.

## 3. Open the docker

**Tools → Scripts → Rim Light Map**, or **Settings → Dockers → Rim Light Map**.

Drag it into your layout like the brush docker, or float it on a second monitor. It follows what you paint.

Two icons hold the settings: the **eye** for the preview and its light, the **sliders** for the rim itself. Press the open icon again to hide the settings and give the picture the whole space.

## 4. Shape the rim

| Setting | What it does | Start with |
| --- | --- | --- |
| Rim Width | Thickness of the rim in pixels | 7 for small sprites, more for large art |
| Softness | 0 is a hard edge, 1 fades across the whole width | 0.8 |
| Dark Up To | No rim from the ground up to this height | 0.10 |
| Full From | Full strength from this height | 0.30 |
| Rim Direction | Light only the edges facing one side | All |

**Keep the base dark.** Where an object stands on the ground, very little light reaches it. A bright line all the way around, including the bottom, makes a sprite look like a sticker. The two height settings handle this for you.

## 5. Test it under a light

Drag the yellow circle around your art, or tick **Rotate clockwise** and watch the light travel. Change the light's colour, intensity and radius to match your scene: warm orange for a sunset, cold blue for night. Lower **Global Light** to judge the rim in the dark.

The preview light does not change the saved map.

## 6. Rim the inner shapes (optional)

Transparency only gives the outer outline. To rim a shape *inside* the picture, such as a leaf in front of a bush, the plugin can follow a colour channel instead: tick **R**, **G** or **B** and move **Colour Threshold**. It outlines the areas where that colour is strong. Edges that no channel separates have to be painted into the map by hand.

## Soft Light: use your own highlights

Choose the side with **Rim Direction**, then raise **From Paint** to turn the bright planes you painted on that side into rim light. **Bright From** sets how bright a plane must be, **Reach** how far in it goes, and **Smooth** adds a soft wash from the edge.

## 7. Save

Press **Save**. You get `yourfile_RimLight.png` next to your painting. If it already exists, the plugin asks before overwriting, so hand touch-ups are not lost by accident.

## Use it in a Krita illustration

1. **Layer → Import/Export → Import Layer...** and choose your `_RimLight.png`.
2. Put that layer in a new group.
3. Above it, inside the group, add a layer filled with your light colour and set it to **Multiply**.
4. Set the **group** to **Addition**.

The black areas add nothing and the white edge glows in your colour. Lower the group's opacity to soften it, or erase parts you do not want.

## Use it in Unity (URP 2D)

1. Import the map and turn **off** *sRGB (Color Texture)*.
2. Select your sprite, open **Sprite Editor → Secondary Textures**, and add it with the name `_MaskTex`.
3. In your 2D Renderer, make sure a Light Blend Style uses **Mask Texture Channel: R**.
4. Give a **Light 2D** that blend style. The rim appears where the light reaches.

The plugin's preview imitates this lighting, so expect it to be close, not identical.

## License

Free to use, including for artwork you sell. The plugin itself may not be sold. See [LICENSE](LICENSE).
