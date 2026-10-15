---
name: api-design
description: Design a REST or JSON API with resources, endpoints, status codes, errors, pagination, and an OpenAPI sketch.
---
Design the API the user describes. Produce something concrete they can review,
not a lecture on REST theory.

1. Identify the core resources (nouns, not verbs). List them with a one-line
   description each. Ask the user to confirm before going further if there are
   more than five.
2. For each resource, define the endpoints:
   - `GET /resources` (list, paginated), `POST /resources` (create),
   - `GET /resources/{id}` (read), `PUT /resources/{id}` (full update),
   - `PATCH /resources/{id}` (partial update), `DELETE /resources/{id}`.
   Only include the ones the application actually needs.
3. Use consistent plural nouns for collections. Nest sub-resources only one
   level deep: `/orders/{id}/items` is fine; deeper nesting is not.
4. Specify status codes for each endpoint:
   - 200 OK, 201 Created, 204 No Content for success.
   - 400 Bad Request (validation), 401 Unauthorized, 403 Forbidden,
     404 Not Found, 409 Conflict, 422 Unprocessable Entity as appropriate.
5. Define a single error envelope used everywhere:
   ```json
   { "error": { "code": "VALIDATION_ERROR", "message": "...", "details": [...] } }
   ```
6. Design pagination with `page` and `per_page` query parameters (or cursor-based
   if the dataset is large or changes often). Include `total`, `page`, and
   `per_page` in the response metadata.
7. Show request and response bodies as JSON examples for the two most important
   endpoints.
8. Produce a minimal OpenAPI 3.1 YAML sketch covering the endpoints, with
   `$ref` for shared schemas. It does not need to be complete, but it should
   be valid and parseable.
9. Note any authentication or rate-limiting decisions the user should make, but
   do not choose for them without asking.
10. If the user has existing code, use read_file to see what routes or models
    exist and align the design with them.
