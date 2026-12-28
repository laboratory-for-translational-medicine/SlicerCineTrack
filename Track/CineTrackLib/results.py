"""
Keeps tracking results as Slicer tables, which are saved with the scene.
"""

import csv

import numpy as np
import slicer

from CineTrackLib.problem import TrackingResult

RESULT_ATTRIBUTE = "SlicerCineTrack.TrackingResult"
# X, Y and Z come first, because the module reads the first three columns of a transforms file
RESULT_COLUMNS = ["X", "Y", "Z", "Image", "Score", "LowScore", "Corrected"]


def addResult(result, name=None):
  """Add the result to the scene as a new table. Without a name, it gets the algorithm and a number."""
  scene = slicer.mrmlScene
  if name:
    name = scene.GenerateUniqueName(name)
  else:
    number = 1
    while scene.GetFirstNodeByName(f"{result.algorithm} {number}"):
      number += 1
    name = f"{result.algorithm} {number}"
  node = scene.AddNewNodeByClass("vtkMRMLTableNode", name)
  writeResult(node, result)
  return node


def writeResult(node, result):
  columns = [*result.translations.T, np.arange(1, len(result.scores) + 1), result.scores,
             result.lowScore.astype(int), result.corrected.astype(int)]
  slicer.util.updateTableFromArray(node, columns, RESULT_COLUMNS)
  for name, value in result.parameters.items():
    node.SetAttribute(f"SlicerCineTrack.{name}", str(value))
  node.SetAttribute(RESULT_ATTRIBUTE, result.algorithm)


def readResult(node):
  columns = {name: np.array(slicer.util.arrayFromTableColumn(node, name)) for name in RESULT_COLUMNS}
  return TrackingResult(
    algorithm=node.GetAttribute(RESULT_ATTRIBUTE),
    translations=np.stack([columns[axis] for axis in "XYZ"], axis=1).astype(float),
    scores=columns["Score"].astype(float),
    lowScore=columns["LowScore"] > 0,
    corrected=columns["Corrected"] > 0)


def exportResult(node, path):
  """Save the result as a transforms file (.csv)."""
  columns = [slicer.util.arrayFromTableColumn(node, name) for name in RESULT_COLUMNS]
  with open(path, "w", newline="", encoding="utf-8") as file:
    writer = csv.writer(file)
    writer.writerow(RESULT_COLUMNS)
    writer.writerows(zip(*[column.tolist() for column in columns]))
