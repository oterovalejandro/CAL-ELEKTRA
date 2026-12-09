"""Calibration of antennas (0.23): antenna factor and its uncertainty.

- ``factor``: the antenna factor of each method (CISPR 16-1-6 and SAE ARP958): three antennas (TAM),
  standard antenna (SAM), two identical antennas, ECSM of monopoles, loops in a TEM cell and pairs of loops.
- ``phase_centre``: phase centres of LPDA (and hybrid) antennas and of horns.
- ``instruments``: the components of the uncertainty of the distance, height and angle meters (not in the
  inventory: fields of the test template).
- ``budget``: the uncertainty budget of each type of antenna and method, with the derivation of the
  distance, height and angle uncertainties to dB.
- ``defaults``: the budgets and the meters by default of each method and type of antenna.
"""
