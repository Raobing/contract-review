/**
 * Enterprise governance extensions.
 *
 * This migration mirrors the production-facing schema additions that were first
 * introduced through startup reconciliation, so future environments can rely on
 * Knex migrations for repeatable schema rollout.
 */

async function ensureColumn(knex, tableName, columnName, addColumn) {
  const tableExists = await knex.schema.hasTable(tableName);
  if (!tableExists) return;
  const columnExists = await knex.schema.hasColumn(tableName, columnName);
  if (!columnExists) {
    await knex.schema.table(tableName, addColumn);
  }
}

exports.up = async function up(knex) {
  await ensureColumn(knex, 'contracts', 'signed_at', (table) => table.timestamp('signed_at'));
  await ensureColumn(knex, 'contracts', 'effective_date', (table) => table.date('effective_date'));
  await ensureColumn(knex, 'contracts', 'expiry_date', (table) => table.date('expiry_date'));
  await ensureColumn(knex, 'contracts', 'archived_at', (table) => table.timestamp('archived_at'));
  await ensureColumn(knex, 'contracts', 'archived_by', (table) => table.integer('archived_by').unsigned().references('id').inTable('users').onDelete('SET NULL'));

  if (!(await knex.schema.hasTable('approval_events'))) {
    await knex.schema.createTable('approval_events', (table) => {
      table.increments('id').primary();
      table.string('tenant_id', 64).notNullable().defaultTo('default');
      table.integer('instance_id').unsigned().references('id').inTable('approval_instances').onDelete('CASCADE');
      table.integer('task_id').unsigned().references('id').inTable('approval_tasks').onDelete('SET NULL');
      table.integer('contract_id').unsigned().references('id').inTable('contracts').onDelete('CASCADE');
      table.string('event_type', 64).notNullable();
      table.integer('actor_user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
      table.text('comment');
      table.jsonb('metadata');
      table.timestamp('created_at').defaultTo(knex.fn.now());
      table.index(['tenant_id', 'instance_id', 'created_at']);
      table.index(['tenant_id', 'contract_id', 'created_at']);
    });
  }

  if (!(await knex.schema.hasTable('monitor_alerts'))) {
    await knex.schema.createTable('monitor_alerts', (table) => {
      table.increments('id').primary();
      table.string('tenant_id', 64).notNullable().defaultTo('default');
      table.string('level', 16).notNullable().defaultTo('warning');
      table.string('type', 64).notNullable();
      table.string('title', 256).notNullable();
      table.text('message');
      table.string('status', 32).notNullable().defaultTo('open');
      table.string('source', 64).notNullable().defaultTo('system');
      table.jsonb('metadata');
      table.timestamp('triggered_at').defaultTo(knex.fn.now());
      table.timestamp('resolved_at');
      table.integer('resolved_by').unsigned().references('id').inTable('users').onDelete('SET NULL');
      table.timestamps(true, true);
      table.index(['tenant_id', 'status', 'triggered_at']);
      table.index(['tenant_id', 'type', 'status']);
    });
  }

  if (!(await knex.schema.hasTable('llm_call_logs'))) {
    await knex.schema.createTable('llm_call_logs', (table) => {
      table.bigIncrements('id').primary();
      table.string('tenant_id', 64).notNullable().defaultTo('default');
      table.integer('user_id').unsigned().references('id').inTable('users').onDelete('SET NULL');
      table.string('feature', 64).notNullable().defaultTo('unknown');
      table.string('model', 128);
      table.string('status', 32).notNullable();
      table.integer('latency_ms');
      table.integer('prompt_tokens').notNullable().defaultTo(0);
      table.integer('completion_tokens').notNullable().defaultTo(0);
      table.integer('total_tokens').notNullable().defaultTo(0);
      table.string('request_id', 128);
      table.text('error_message');
      table.jsonb('metadata');
      table.timestamp('created_at').defaultTo(knex.fn.now());
      table.index(['tenant_id', 'created_at']);
      table.index(['tenant_id', 'feature', 'created_at']);
      table.index(['tenant_id', 'status', 'created_at']);
    });
  }
};

exports.down = async function down(knex) {
  await knex.schema.dropTableIfExists('llm_call_logs');
  await knex.schema.dropTableIfExists('monitor_alerts');
  await knex.schema.dropTableIfExists('approval_events');

  for (const column of ['archived_by', 'archived_at', 'expiry_date', 'effective_date', 'signed_at']) {
    const exists = await knex.schema.hasColumn('contracts', column).catch(() => false);
    if (exists) {
      await knex.schema.table('contracts', (table) => table.dropColumn(column));
    }
  }
};
