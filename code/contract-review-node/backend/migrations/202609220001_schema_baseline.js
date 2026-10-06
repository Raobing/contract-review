/**
 * Baseline migration marker.
 *
 * Existing development databases are still reconciled by database-check.js.
 * New production schema changes should be added as incremental Knex migrations
 * after this baseline instead of being silently introduced at startup.
 */

exports.up = async function up(knex) {
  const exists = await knex.schema.hasTable('schema_baseline_markers');
  if (!exists) {
    await knex.schema.createTable('schema_baseline_markers', (table) => {
      table.increments('id').primary();
      table.string('name', 128).notNullable().unique();
      table.timestamp('created_at').defaultTo(knex.fn.now());
    });
  }
  await knex('schema_baseline_markers')
    .insert({ name: 'contract-review-enterprise-baseline' })
    .onConflict('name')
    .ignore();
};

exports.down = async function down(knex) {
  await knex('schema_baseline_markers')
    .where({ name: 'contract-review-enterprise-baseline' })
    .del()
    .catch(() => {});
};
