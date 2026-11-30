-- A request to support a current layer (docs#support): the layer's id. Blank for a request for a new layer.
-- A supporter pays to keep the layer refreshed and fixed and is credited "Supported by <credit_name>" for the
-- term; the owner checks the layer can be supported (open and curated) before arranging payment.
ALTER TABLE layer_requests ADD COLUMN support_layer TEXT NOT NULL DEFAULT '';
