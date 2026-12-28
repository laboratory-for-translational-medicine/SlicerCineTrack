"""
Reads one file that holds a whole series of images. Does not use Slicer, so that it can be tested alone.
"""

import os

import SimpleITK as sitk


def seriesLayout(path):
  """
  Find out how the images are stored in a file, without reading the pixels.
  :return: "time" if the file holds a series, "slices" if it holds one 3D image with several slices,
    or "image" for all other files
  """
  reader = sitk.ImageFileReader()
  reader.SetFileName(path)
  try:
    reader.ReadImageInformation()
  except RuntimeError:  # a format that only Slicer reads
    return "image"
  if reader.GetDimension() == 4:
    return "time" if reader.GetSize()[3] > 1 else "image"
  # Slicer stores a series as one value per time point in each voxel. Other files do this for colors
  isList = reader.HasMetaDataKey("NRRD_kinds[0]") and reader.GetMetaData("NRRD_kinds[0]") == "list"
  if reader.GetNumberOfComponents() > 1 and (isList or ".seq." in os.path.basename(path).lower()):
    return "time"
  return "slices" if reader.GetDimension() == 3 and reader.GetSize()[2] > 1 else "image"


def readSeries(path):
  """
  Read all images of a file with the layout "time" or "slices". The slices are taken as images of the
  same plane, one after the other in time.
  """
  image = sitk.ReadImage(path)
  if image.GetDimension() == 4:
    width, height, depth, count = image.GetSize()
    return [sitk.Extract(image, (width, height, depth, 0), (0, 0, 0, index)) for index in range(count)]
  if seriesLayout(path) == "time":
    return [sitk.VectorIndexSelectionCast(image, index)
            for index in range(image.GetNumberOfComponentsPerPixel())]
  slices = [image[:, :, index:index + 1] for index in range(image.GetDepth())]
  for plane in slices:
    plane.SetOrigin(image.GetOrigin())
  return slices
