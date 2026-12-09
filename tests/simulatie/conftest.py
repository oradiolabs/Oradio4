"""
Regressie-tests: vóór de eerste I2CService moet de nep-bus te vinden zijn,
anders blijft die singleton de hele run zonder bus.
"""

from oradiotest import simulatie

simulatie.na_import_i2c()
