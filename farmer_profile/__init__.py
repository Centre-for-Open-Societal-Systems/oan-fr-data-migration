"""Migration of farmer profile (Gen1, Odoo g2p_ati) records into the Farmer registry.

source     reads the Odoo database
codes      Odoo values to registry codes
geo        Gen 1 location codes to Master Data units (one to one) and hierarchy
transform  Odoo records to registry rows, with the problems found (no I/O)
load       writes the rows through the registry's own models
"""
