# SlicerCineTrack

[![main branch](https://github.com/laboratory-for-translational-medicine/SlicerCineTrack/actions/workflows/build-test.yml/badge.svg?branch=main)](https://github.com/laboratory-for-translational-medicine/SlicerCineTrack/actions/workflows/build-test.yml)

SlicerCineTrack is a 3D Slicer extension to track a target, such as a tumour, through a series of medical images over time (cine images). You can play the result on the images, correct it by hand, and compare it with other tracking results.

![A tumour in the lung is tracked through a CT series, and the result is compared with the doctor's outlines](Screenshots/compare-results.png)

**DISCLAIMER**: This software is not intended for clinical use.

## Module

* **Track**: tracks a target through cine images, plays tracking results on the images, and compares two results.

## Installation

1) Install the "SlicerCineTrack" extension from the Extensions Manager of 3D Slicer.

2) Restart 3D Slicer. The module is in the module list under `Sequences` -> `Track`.

## Tutorial 1: Track a Target

1) Open the `Sample Data` module, and click `CineTrackLung` in the `CineTrack` group. The `Track` module opens with 10 CT images of one breath, the tumour, and the movement of the tumour from the doctor's outlines.

2) In the `Track Target` section, press `Run Tracking`. The outline of the target is green.

3) In the `Sequence` section, press `Play`. To see the body in the 3D view, select `Show Images in 3D` in the `Overlay` section.

4) Open the `Compare Results` section. The chart shows the tracked movement (green) and the doctor's outlines (pink). Click the chart to go to an image.

5) If the target is in the wrong place in an image, go to that image and press `Move Target`. Drag the gray dot, or type the position, then press `Use This Position`. The correction goes into a copy of the result.

   ![The target is moved by hand in one image](Screenshots/correct-image.png)

6) Press `Run Tracking` again. The tracking keeps your corrected positions, and starts from the nearest one for each image.

7) Press `Export...` to save the result as a transforms file (`.csv`). Press `Import...` to load a transforms file from another program and compare it.

### Use Your Own Images

1) Select the `Cine Image Files`. You can use:

   * One file for each time point (2D images or 3D volumes).
   * One file with all time points: a 4D file, a `.seq.nrrd` file, or a 3D file in which each slice is a time point.

2) If the cine images show planes in more than one direction (for example sagittal and coronal), select a 3D `Reference Volume`. The target is outlined on this volume. The `CineTrackMRPlanes` sample shows this case.

3) Select a segmentation file of the target. As an alternative, select the `Start Image`, press `Draw Target`, outline the target, and press `Use This Target`.

4) Select an algorithm, and press `Run Tracking`:

   | Algorithm | What it does | When to use it |
   |---|---|---|
   | Template matching | Looks for the place that looks most like the target | The first choice |
   | Image registration | Starts from the template match, then aligns the target region in small steps | To compare, or for 3D images |
   | No tracking | Keeps the target at the start position | To see how much the target moves |

The section lists the images with a low match score. Check these images first. The target can also be in the wrong place in an image that is not in the list, so play the full result.

The algorithms move the target. They do not rotate it or change its shape.

## Tutorial 2: Play a Tracking Result

1) Download and unzip a sample dataset:

   * [Dataset 1](https://github.com/laboratory-for-translational-medicine/SlicerCineTrack/releases/download/v1.0.0-SlicerCineTrack/Data.zip)
   * [Dataset 2](https://drive.google.com/drive/folders/1A3PzCHIua4ExnR30SYjGjLcnUbnd_KFz?usp=sharing)

2) Use the input selectors to import the sample data. For Dataset 1:

   * Cine Image Files: `Data/2D Cine Images`
   * Segmentation File: `Data/Segmentation.mha`
   * Transforms File: `Data/Transforms.csv`

3) Press `Apply`, then press `Play`.

[This video](https://github.com/user-attachments/assets/d72f8d53-ca74-4ec4-a0d0-8e7131de3a62) shows these steps. The [documentation page](https://slicercinetrack.github.io/Documentation) describes the file formats and all controls of the player.

## Publication

If you use SlicerCineTrack in your research, please cite:

> Tran H, Mesrkhani T, Banh J, Caro Lopez N, Guru Prasad V, Jalil S, Afzal M, Lugez E. SlicerCineTrack: An open-source research toolkit for target tracking verification in 3D Slicer. Computer Methods and Programs in Biomedicine. 2025;258:108497. https://doi.org/10.1016/j.cmpb.2024.108497

## Development

1) Clone this repository:
   ```
   git clone https://github.com/laboratory-for-translational-medicine/SlicerCineTrack.git
   ```

2) In 3D Slicer, open `Edit` -> `Application Settings` -> `Modules`, and add the path of the `SlicerCineTrack/Track` folder to `Additional module paths`. Click the `>>` button to see the `Add` button. Then restart 3D Slicer.

| Folder | Content |
|---|---|
| `Track` | The module |
| `Track/CineTrackLib` | Tracking algorithms, and the `Track Target` and `Compare Results` sections |
| `Track/Resources` | Icons and the user interface file |
| `Track/Testing` | Tests that run without 3D Slicer: `python -m unittest discover -s Track/Testing/Python` (needs `numpy` and `SimpleITK`) |

See the [development guide](https://github.com/laboratory-for-translational-medicine/SlicerCineTrack/wiki/SlicerCineTrack-Development-Guide) for more information.

## License

SlicerCineTrack has a BSD 4-Clause license. See [LICENSE.txt](LICENSE.txt).

The `CineTrackLung` sample and the pictures on this page come from the [4D-Lung collection](https://doi.org/10.7937/K9/TCIA.2016.ELN8YGLE) of The Cancer Imaging Archive (Hugo et al., 2016), under the [Creative Commons Attribution 3.0](https://creativecommons.org/licenses/by/3.0/) license. The images were cropped and reduced in size.
