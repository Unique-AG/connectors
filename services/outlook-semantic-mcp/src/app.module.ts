import assert from 'node:assert';
import { AesGcmEncryptionModule, AesGcmEncryptionService } from '@unique-ag/aes-gcm-encryption';
import { createLoggerOptions } from '@unique-ag/logger';
import { McpAuthJwtGuard, McpOAuthModule } from '@unique-ag/mcp-oauth';
import { McpModule } from '@unique-ag/mcp-server-module';
import { ProbeModule } from '@unique-ag/probe';
import { type ProxyConfig, ProxyModule, ProxyService, proxyConfig } from '@unique-ag/proxy';
import { UniqueApiModule } from '@unique-ag/unique-api';
import { AmqpConnection } from '@golevelup/nestjs-rabbitmq';
import { CACHE_MANAGER, CacheModule } from '@nestjs/cache-manager';
import { Module } from '@nestjs/common';
import { ConfigModule, ConfigService } from '@nestjs/config';
import { APP_FILTER, APP_GUARD, APP_INTERCEPTOR, APP_PIPE } from '@nestjs/core';
import { ScheduleModule } from '@nestjs/schedule';
import { context, trace } from '@opentelemetry/api';
import { Cache } from 'cache-manager';
import { MetricService, OpenTelemetryModule } from 'nestjs-otel';
import { LoggerModule } from 'nestjs-pino';
import { ZodSerializerInterceptor, ZodValidationPipe } from 'nestjs-zod';
import { typeid } from 'typeid-js';
import * as packageJson from '../package.json';
import { AMQPModule } from './amqp/amqp.module';
import { AdminConsentController } from './auth/admin-consent.controller';
import { McpOAuthStore } from './auth/mcp-oauth.store';
import {
  createMicrosoftOAuthProvider,
  microsoftClientAuthentication,
} from './auth/microsoft.provider';
import {
  type AMQPConfig,
  type AppConfig,
  type AppConfigNamespaced,
  type AuthConfig,
  type AuthConfigNamespaced,
  amqpConfig,
  appConfig,
  authConfig,
  type DatabaseConfig,
  databaseConfig,
  type EncryptionConfig,
  encryptionConfig,
  featuresConfig,
  type MicrosoftConfig,
  type MicrosoftConfigNamespaced,
  microsoftConfig,
  rateLimitConfig,
  type UniqueConfig,
  type UniqueConfigNamespaced,
  uniqueConfig,
} from './config';
import { delegatedAccessConfig } from './config/delegated-access.config';
import { ingestionConfig } from './config/ingestion.config';
import { DRIZZLE, DrizzleDatabase, DrizzleModule } from './db/drizzle.module';
import { registerBackendModule } from './features/backend.module';
import { HealthModule } from './health/health.module';
import { ManifestController } from './manifest.controller';
import { MsGraphModule } from './msgraph/msgraph.module';
import { buildServerInstructions } from './server.instructions';
import { serverIcons } from './server-icons';
import { GraphErrorFilter } from './utils/graph-error.filter';
import { deploymentSecrets } from './utils/log-secrets';

@Module({
  imports: [
    ConfigModule.forRoot({
      isGlobal: true,
      envFilePath: process.env.NODE_ENV === 'test' ? '.env.test' : '.env',
      load: [
        amqpConfig,
        appConfig,
        authConfig,
        databaseConfig,
        encryptionConfig,
        featuresConfig,
        microsoftConfig,
        rateLimitConfig,
        uniqueConfig,
        delegatedAccessConfig,
        ingestionConfig,
        proxyConfig,
      ],
    }),
    ProxyModule.forRootAsync({
      inject: [ConfigService],
      useFactory: (config: ConfigService<UniqueConfigNamespaced, true>) => {
        const unique = config.get('unique', { infer: true });
        return { isExternal: unique.enabled && unique.serviceAuthMode === 'external' };
      },
    }),
    ScheduleModule.forRoot(),
    LoggerModule.forRootAsync({
      inject: [
        appConfig.KEY,
        amqpConfig.KEY,
        authConfig.KEY,
        databaseConfig.KEY,
        encryptionConfig.KEY,
        microsoftConfig.KEY,
        proxyConfig.KEY,
        uniqueConfig.KEY,
      ],
      useFactory: (
        config: AppConfig,
        amqp: AMQPConfig,
        auth: AuthConfig,
        database: DatabaseConfig,
        encryption: EncryptionConfig,
        microsoft: MicrosoftConfig,
        proxy: ProxyConfig,
        unique: UniqueConfig,
      ) => {
        const loggerOptions = createLoggerOptions({
          secrets: deploymentSecrets({
            amqp,
            auth,
            database,
            encryption,
            microsoft,
            proxy,
            unique,
          }),
        });
        return {
          ...loggerOptions,
          pinoHttp: {
            ...loggerOptions.pinoHttp,
            level: config.logLevel,
            mixin: () => {
              // For some reason open telemetry pino integration which we are using is not adding
              // this properties to the logs, in order to bridge the gap between logs and traces
              // I added them manually but we should debug the shared package.
              const span = trace.getActiveSpan();
              if (!span?.isRecording()) {
                return {};
              }
              const ctx = span.spanContext();
              return { trace_id: ctx.traceId, span_id: ctx.spanId, trace_flags: ctx.traceFlags };
            },
            genReqId: () => {
              const ctx = trace.getSpanContext(context.active());
              if (!ctx) {
                return typeid('trace').toString();
              }
              return ctx.traceId;
            },
          },
        };
      },
    }),
    AesGcmEncryptionModule.registerAsync({
      isGlobal: true,
      inject: [encryptionConfig.KEY],
      useFactory: (config: EncryptionConfig) => ({
        key: config.key.value,
      }),
    }),
    CacheModule.register({
      isGlobal: true,
    }),
    ProbeModule.forRoot({
      VERSION: packageJson.version,
    }),
    OpenTelemetryModule.forRoot({
      metrics: {
        hostMetrics: true,
      },
    }),
    McpOAuthModule.forRootAsync({
      imports: [DrizzleModule],
      inject: [
        ConfigService,
        AesGcmEncryptionService,
        DRIZZLE,
        CACHE_MANAGER,
        MetricService,
        AmqpConnection,
        ProxyService,
      ],
      useFactory: async (
        configService: ConfigService<
          AppConfigNamespaced & MicrosoftConfigNamespaced & AuthConfigNamespaced,
          true
        >,
        aesService: AesGcmEncryptionService,
        drizzle: DrizzleDatabase,
        cacheManager: Cache,
        metricService: MetricService,
        amqpConnection: AmqpConnection,
        proxyService: ProxyService,
      ) => ({
        provider: createMicrosoftOAuthProvider(
          proxyService.getDispatcher({ mode: 'always' }),
          configService.get('microsoft.signInTenantId', { infer: true }),
          configService.get('microsoft.allowedTenantIds', { infer: true }),
        ),

        clientId: configService.get('microsoft.clientId', { infer: true }),
        clientAuthentication: microsoftClientAuthentication(
          configService.get('microsoft', { infer: true }),
        ),
        hmacSecret: configService.get('auth.hmacSecret', { infer: true }).value,

        serverUrl: configService.get('app.selfUrl', { infer: true }).toString().slice(0, -1),
        resource: new URL('/mcp', configService.get('app.selfUrl', { infer: true })).toString(),

        accessTokenExpiresIn: configService.get('auth.accessTokenExpiresInSeconds', {
          infer: true,
        }),
        refreshTokenExpiresIn: configService.get('auth.refreshTokenExpiresInSeconds', {
          infer: true,
        }),
        refreshTokenExpiry: configService.get('auth.refreshTokenExpiry', { infer: true }),
        disableRateLimiting: configService.get('auth.disableRateLimiting', { infer: true }),

        oauthStore: new McpOAuthStore(
          drizzle,
          aesService,
          cacheManager,
          amqpConnection,
          configService.get('auth.hmacSecret', { infer: true }).value,
        ),
        encryptionService: aesService,
        metricService,
      }),
    }),
    McpModule.forRoot({
      name: 'outlook-semantic-mcp',
      version: packageJson.version,
      instructions: buildServerInstructions(),
      icons: serverIcons,
      streamableHttp: {
        enableJsonResponse: false,
        sessionIdGenerator: () => typeid('session').toString(),
        statelessMode: false,
      },
      mcpEndpoint: 'mcp',
      rateLimit: {
        config: rateLimitConfig.KEY,
        getRequestKey: (request) => {
          const userProfileId = (request.raw as { user?: { userProfileId?: string } }).user
            ?.userProfileId;
          assert.ok(userProfileId, 'McpAuthJwtGuard sets the user profile on every MCP request');
          return userProfileId;
        },
      },
    }),
    MsGraphModule,
    AMQPModule,
    UniqueApiModule.forRoot({
      observability: {
        metricPrefix: 'osm_unique_api',
        loggerContext: 'UniqueApi',
      },
    }),
    HealthModule,
    registerBackendModule(),
  ],
  controllers: [ManifestController, AdminConsentController],
  providers: [
    { provide: APP_FILTER, useClass: GraphErrorFilter },
    { provide: APP_GUARD, useClass: McpAuthJwtGuard },
    { provide: APP_PIPE, useClass: ZodValidationPipe },
    { provide: APP_INTERCEPTOR, useClass: ZodSerializerInterceptor },
  ],
})
export class AppModule {}
