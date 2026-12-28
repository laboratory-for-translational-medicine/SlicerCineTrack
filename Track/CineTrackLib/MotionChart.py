"""
Line chart of the target motion, one point per image.
"""

import ctk
import numpy as np
import qt
import vtk

LIGHT_COLORS = {"background": "#ffffff", "text": "#191919", "grid": "#e4e4e4", "marker": "#666666"}
DARK_COLORS = {"background": "#191919", "text": "#efefef", "grid": "#3a3a3a", "marker": "#9c9c9c"}


class MotionChart:
  """
  :param onImageClicked: called with the image number when the user clicks in the chart
  """

  def __init__(self, onImageClicked):
    self.widget = ctk.ctkVTKChartView()
    self.widget.setMinimumHeight(190)
    self.widget.setToolTip("Click to go to an image.")
    self.chart = self.widget.chart()
    self.chart.SetZoomWithMouseWheel(False)
    self.chart.GetLegend().SetHorizontalAlignment(vtk.vtkChartLegend.LEFT)
    self.chart.GetLegend().SetVerticalAlignment(vtk.vtkChartLegend.TOP)
    self.marker = None
    self._clickFilter = _ClickFilter(self, onImageClicked)
    self.widget.installEventFilter(self._clickFilter)

  def show(self, lines, title):
    """
    :param lines: list of (name, one value per image, color, indices of the images to mark with a dot)
    :param title: name and unit of the values
    """
    self.chart.ClearPlots()
    dark = self.widget.palette.color(qt.QPalette.Window).lightness() < 128
    colors = {name: qt.QColor(code) for name, code in (DARK_COLORS if dark else LIGHT_COLORS).items()}
    values = np.concatenate([line[1] for line in lines])
    low, high = (np.nanmin(values), np.nanmax(values)) if np.isfinite(values).any() else (0, 1)
    space = max(0.08 * (high - low), 0.05)
    self.range = (low - space, high + space)

    self.marker = self._addPlot(vtk.vtkChart.LINE, "", [1, 1], self.range, colors["marker"], 1.5)
    self.marker.GetPen().SetLineType(vtk.vtkPen.DASH_LINE)
    self.marker.SetLegendVisibility(False)
    count = max(len(line[1]) for line in lines)
    for name, line, color, dots in lines:
      plot = self._addPlot(vtk.vtkChart.LINE, name, np.arange(1, len(line) + 1), line, color, 2)
      plot.SetTooltipLabelFormat("%l\nImage %x: %y")
      if len(dots):
        points = self._addPlot(vtk.vtkChart.POINTS, "", np.array(dots) + 1, line[dots], color, 2)
        points.SetMarkerStyle(vtk.vtkPlotPoints.CIRCLE)
        points.SetMarkerSize(9)
        points.SetLegendVisibility(False)
        points.SetTooltipLabelFormat("Corrected by hand\nImage %x: %y")

    self.chart.SetShowLegend(len(lines) > 1)
    self.chart.GetLegend().GetLabelProperties().SetColor(*_rgb(colors["text"]))
    self.chart.GetLegend().GetBrush().SetOpacity(0)
    self.chart.GetLegend().GetPen().SetOpacity(0)
    self.chart.GetBackgroundBrush().SetColor(*_rgb(colors["background"], 255), 255)
    for position, name, limits in ((vtk.vtkAxis.BOTTOM, "Image", (1, max(2, count))),
                                   (vtk.vtkAxis.LEFT, title, self.range)):
      axis = self.chart.GetAxis(position)
      axis.SetTitle(name)
      axis.SetBehavior(vtk.vtkAxis.FIXED)
      axis.SetRange(*limits)
      axis.GetPen().SetColor(*_rgb(colors["grid"], 255))
      axis.GetGridPen().SetColor(*_rgb(colors["grid"], 255))
      for properties in (axis.GetTitleProperties(), axis.GetLabelProperties()):
        properties.SetColor(*_rgb(colors["text"]))
        properties.SetBold(False)
        properties.SetFontSize(12)
    imageAxis = self.chart.GetAxis(vtk.vtkAxis.BOTTOM)
    imageAxis.SetGridVisible(False)
    positions, labels = vtk.vtkDoubleArray(), vtk.vtkStringArray()
    for number in _imageTicks(count):
      positions.InsertNextValue(number)
      labels.InsertNextValue(str(number))
    imageAxis.SetCustomTickPositions(positions, labels)
    self._render()

  def showImage(self, number):
    """Move the dashed line to this image."""
    if self.marker:
      self.marker.SetInputData(_table([number, number], self.range), 0, 1)
      self._render()

  def _render(self):
    if self.widget.isVisible():
      self.widget.renderWindow().Render()

  def _addPlot(self, kind, name, x, y, color, width):
    plot = self.chart.AddPlot(kind)
    plot.SetInputData(_table(x, y), 0, 1)
    plot.SetLabel(name)
    plot.SetColor(*_rgb(color, 255), 255)
    plot.SetWidth(width)
    return plot

  def imageAt(self, x):
    """:param x: distance from the left side of the widget"""
    axis = self.chart.GetAxis(vtk.vtkAxis.BOTTOM)
    left, right = axis.GetPoint1()[0], axis.GetPoint2()[0]
    share = (x * self.widget.devicePixelRatioF() - left) / max(1.0, right - left)
    value = axis.GetMinimum() + share * (axis.GetMaximum() - axis.GetMinimum())
    return int(round(min(max(value, axis.GetMinimum()), axis.GetMaximum())))


class _ClickFilter(qt.QObject):

  def __init__(self, chart, onImageClicked):
    super().__init__(chart.widget)
    self.chart = chart
    self.onImageClicked = onImageClicked

  def eventFilter(self, widget, event):
    if event.type() == qt.QEvent.MouseButtonPress:
      if self.chart.marker:
        self.onImageClicked(self.chart.imageAt(event.x()))
      return True
    return False


def _imageTicks(count):
  """Return about eight round image numbers, and always the first."""
  step = next(step for step in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 10 ** 9) if count / step <= 10)
  return [1] + [number for number in range(step, count + 1, step) if number > 1]


def _table(x, y):
  table = vtk.vtkTable()
  for name, values in (("Image", x), ("Value", y)):
    column = vtk.vtkDoubleArray()
    column.SetName(name)
    for value in values:
      column.InsertNextValue(float(value))
    table.AddColumn(column)
  return table


def _rgb(color, scale=1):
  values = (color.red(), color.green(), color.blue())
  return values if scale == 255 else tuple(value / 255 for value in values)
