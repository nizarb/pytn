"use strict";

SwaggerUIBundle({
  url: "/api/openapi.json",
  dom_id: "#docs",
  deepLinking: true,
  // By default this sends the API description to an outside service.
  validatorUrl: null,
});
