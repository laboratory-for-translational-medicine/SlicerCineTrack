"""
Sample data of this extension in Slicer's Sample Data module.
"""

import glob
import os

import slicer

CATEGORY = "CineTrack"
RELEASES = "https://github.com/laboratory-for-translational-medicine/SlicerCineTrack/releases/download"
ICONS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Resources", "Icons")

# Paths inside the zip file. "expert" is True if the transforms file is good enough to compare with
SAMPLES = {
  "CineTrackLung": {
    "uri": f"{RELEASES}/sample-data/lung-4dct-small.zip",
    "checksum": "SHA256:9e390aaebcba135152b35fb19541252aa3ada8d69a658b82d2136d8d2a181aec",
    "images": "lung-4dct-small/Images/lung_*.mha",
    "target": "lung-4dct-small/Tumour.mha",
    "reference": None,
    "transforms": "lung-4dct-small/Doctor_motion.csv",
    "title": "Doctor's outlines",
    "expert": True,
  },
  "CineTrackMRPlanes": {
    "uri": f"{RELEASES}/v1.0.0-SlicerCineTrack/Data.zip",
    "checksum": "SHA256:82912fdb48a7b427df3df8cc8b0ee61ac5055c7478794d337f46d15aca15aaed",
    "images": "Data/2D Cine Images/*.mha",
    "target": "Data/Segmentation.mha",
    "reference": "Data/Volume3D.mha",
    "transforms": "Data/Transforms.csv",
    "title": "Transforms of the sample",
    "expert": False,
  },
}


def registerSamples():
  import SampleData
  for name, sample in SAMPLES.items():
    SampleData.SampleDataLogic.registerCustomSampleDataSource(
      category=CATEGORY,
      sampleName=name,
      uris=sample["uri"],
      checksums=sample["checksum"],
      fileNames=f"{name}.zip",
      loadFileTypes="ZipFile",
      thumbnailFileName=os.path.join(ICONS, f"{name}.png"),
      customDownloader=openSample)


def openSample(source):
  """Download a sample, and open it in the Track module."""
  # The logic of the Sample Data module shows the progress to the user
  logic = slicer.modules.sampledata.widgetRepresentation().self().logic
  folders = logic.downloadFromSource(source)
  if folders:
    loadSample(source.sampleName, folders[0])


def loadSample(name, folder):
  sample = SAMPLES[name]
  slicer.util.selectModule("Track")
  widget = slicer.modules.track.widgetRepresentation().self()
  widget.onResetButton()
  widget.selector2DImagesFiles.paths = sorted(glob.glob(os.path.join(folder, sample["images"])))
  widget.selector3DSegmentationFiles.paths = [os.path.join(folder, sample["target"])]
  if sample["reference"]:
    widget.trackingPanel.referenceSelector.currentPath = os.path.join(folder, sample["reference"])
  result = widget.trackingPanel.importResult(os.path.join(folder, sample["transforms"]), sample["title"])
  if sample["expert"]:
    widget.comparePanel.otherSelector.setCurrentNode(result)
